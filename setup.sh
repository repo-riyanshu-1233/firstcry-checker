#!/data/data/com.termux/files/usr/bin/bash
set -e
cd "$(dirname "$0")"

BOLD="\033[1m"
DIM="\033[2m"
CYAN="\033[36m"
GREEN="\033[32m"
YELLOW="\033[33m"
RED="\033[31m"
RESET="\033[0m"

clear
echo -e "${CYAN}${BOLD}╭────────────────────────────────────────╮${RESET}"
echo -e "${CYAN}${BOLD}│${RESET}${BOLD}   FIRSTCRY HOT WHEELS CHECKER SETUP    ${RESET}${CYAN}${BOLD}│${RESET}"
echo -e "${CYAN}${BOLD}│${RESET}${GREEN}${BOLD}        Created by Riyanshu Sinh        ${RESET}${CYAN}${BOLD}│${RESET}"
echo -e "${CYAN}${BOLD}│${RESET}${DIM}     Termux Edition • Local & Safe      ${RESET}${CYAN}${BOLD}│${RESET}"
echo -e "${CYAN}${BOLD}╰────────────────────────────────────────╯${RESET}"
echo ""
echo -e "${DIM}[1/2] Checking Termux packages (python, curl)...${RESET}"
pkg update -y >/dev/null 2>&1 || true
pkg install -y python curl >/dev/null 2>&1 || pkg install -y python curl

echo -e "${DIM}[2/2] Installing Python libraries...${RESET}"
pip install -q -r requirements.txt 2>/dev/null || pip install -r requirements.txt

echo -e "${GREEN}✓ Packages ready!${RESET}"
sleep 1

if [ -f config.yaml ]; then
    echo ""
    printf "%b?%b config.yaml already exists. Reconfigure? %b(y/N):%b " "$YELLOW" "$RESET" "$DIM" "$RESET"
    read -r REDO
    if [ "$REDO" != "y" ] && [ "$REDO" != "Y" ]; then
        echo ""
        echo -e "${GREEN}✓ Existing config.yaml kept unchanged.${RESET}"
        echo -e "  Test:  ${YELLOW}python bot.py --test-alert${RESET}"
        echo -e "  Check: ${CYAN}python bot.py --once${RESET}"
        echo -e "  Start: ${GREEN}bash start.sh${RESET}"
        echo -e "  ${DIM}Created by Riyanshu Sinh${RESET}"
        exit 0
    fi
fi

TMP_PY="$(mktemp)"
trap 'rm -f "$TMP_PY"' EXIT
cat > "$TMP_PY" <<'PYEOF'
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit
import yaml

B = "\033[1m"
D = "\033[2m"
C = "\033[36m"
G = "\033[32m"
Y = "\033[33m"
R = "\033[31m"
X = "\033[0m"
W = 40

UPPER_TOKENS = {
    "rs", "gt", "gtr", "amg", "bmw", "suv", "rc", "hw", "vw",
    "mg", "tv", "led", "jdm", "ev", "xr", "se", "xl", "dx",
}

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 13; Mobile) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Mobile Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
}

DEFAULTS = {
    "pincode": "",
    "search_queries": ["hot wheels"],
    "search_urls": [],
    "must_contain": ["hot wheels", "hotwheels"],
    "only_if_name_has": [],
    "watch_urls": [],
    "poll_interval_seconds": 180,
    "jitter_seconds": 15,
    "min_out_of_stock_minutes": 15,
    "warmup_minutes": 10,
    "gone_minutes": 180,
    "failure_alert_threshold": 5,
    "http_client": "auto",
    "request_timeout_seconds": 25,
    "raw_cookie": "",
    "custom_headers": {},
    "alerts": {
        "telegram": {"enabled": True, "bot_token": "", "chat_id": ""},
        "termux": {"enabled": False},
    },
}

def clean_url(url, keep_query=False):
    url = (url or "").strip()
    if not url:
        return ""
    if "://" not in url:
        if url.lower().startswith(("firstcry.com", "www.firstcry.com", "fclinks.firstcry.com")):
            url = "https://" + url
        else:
            return url
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/")
    query = parts.query if keep_query else ""
    return urlunsplit((scheme, netloc, path, query, ""))

def _smart_word(w):
    low = w.lower()
    if low in UPPER_TOKENS:
        return low.upper()
    if re.search(r"[a-z]", low) and re.search(r"\d", low):
        return low.upper()
    return low.capitalize()

def product_name_from_url(url):
    parts = [unquote(p) for p in urlsplit(url).path.split("/") if p]
    if not parts:
        return ""
    if parts[-1].lower() == "product-detail":
        parts = parts[:-1]
    slug = ""
    for i, seg in enumerate(parts):
        if re.fullmatch(r"\d{6,}", seg) and i > 0:
            slug = parts[i - 1]
            break
    if not slug:
        for seg in reversed(parts):
            if not re.fullmatch(r"\d+", seg):
                slug = seg
                break
    slug = re.sub(r"[-_]+", " ", slug).strip()
    if not slug or (" " not in slug and len(slug) <= 10):
        return ""
    return " ".join(_smart_word(w) for w in slug.split())

def _extract_title_from_html(html):
    try:
        from bs4 import BeautifulSoup
    except Exception:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all("script", type=re.compile("ld\\+json", re.I)):
        raw = (tag.string or tag.get_text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            obj = stack.pop(0)
            if isinstance(obj, dict):
                otype = obj.get("@type")
                types = otype if isinstance(otype, list) else [otype]
                if any(str(t).lower() == "product" for t in types):
                    nm = str(obj.get("name") or "").strip()
                    if nm:
                        return nm
                graph = obj.get("@graph")
                if isinstance(graph, list):
                    stack.extend(graph)
            elif isinstance(obj, list):
                stack.extend(obj)
    og_t = soup.find("meta", property="og:title")
    if og_t and og_t.get("content"):
        name = str(og_t.get("content")).strip()
    else:
        h1 = soup.find("h1")
        if h1:
            name = " ".join(h1.get_text(" ", strip=True).split())
        elif soup.title:
            name = soup.title.get_text(" ", strip=True)
        else:
            return ""
    name = re.sub(r"\s*[-|]\s*firstcry.*$", "", name, flags=re.I).strip()
    low = name.lower()
    if not name or any(bad in low for bad in ("access denied", "cloudflare", "verify you are human", "firstcry.com")):
        return ""
    return name

def resolve_link_info(url):
    final_url = url
    name = ""
    if "firstcry.com" in url.lower():
        try:
            import requests
            resp = requests.get(url, headers=DEFAULT_HEADERS, timeout=7, allow_redirects=True)
            cand = clean_url(str(resp.url))
            if "firstcry.com" in cand.lower() and (
                "product-detail" in cand.lower() or re.search(r"/\d{6,}(?:/|$)", cand)
            ):
                final_url = cand
            if resp.status_code == 200 and len(resp.text or "") > 1200:
                name = _extract_title_from_html(resp.text)
        except Exception:
            pass
    if not name:
        name = product_name_from_url(final_url) or product_name_from_url(url) or "Name fetch failed (will check on run)"
    return final_url, name

def clear_screen():
    if sys.stdout.isatty():
        print("\033[2J\033[H", end="", flush=True)

def header(title, subtitle=""):
    clear_screen()
    print(f"{C}{B}╭{'─' * W}╮{X}")
    print(f"{C}{B}│{X} {B}{title.center(W - 2)}{X} {C}{B}│{X}")
    if subtitle:
        print(f"{C}{B}│{X} {D}{subtitle.center(W - 2)}{X} {C}{B}│{X}")
    print(f"{C}{B}╰{'─' * W}╯{X}\n")

def ask_pincode():
    while True:
        raw = input(f"{C}›{X} Pincode {D}(6 digits, Enter to skip){X}: ").strip()
        if not raw:
            return ""
        if raw.isdigit() and len(raw) == 6:
            return raw
        print(f"  {R}!{X} Enter a valid 6-digit pincode or press Enter.")

def ask_interval():
    while True:
        raw = input(f"{C}›{X} Interval in seconds {D}(default: 180){X}: ").strip()
        if not raw:
            return 180
        try:
            val = int(raw)
        except ValueError:
            print(f"  {R}!{X} Enter a valid number (e.g. 120, 180, 300).")
            continue
        if val < 60:
            print(f"  {R}!{X} Minimum allowed interval is 60 seconds.")
            continue
        return val

def format_interval(seconds):
    mins = seconds / 60.0
    if float(mins).is_integer():
        return f"{seconds}s ({int(mins)} min)"
    return f"{seconds}s ({mins:.1f} min)"

def calc_jitter(interval):
    return min(20, max(5, interval // 12))

def ask_nonempty(prompt):
    while True:
        val = input(f"{C}›{X} {prompt}").strip()
        if val:
            return val
        print(f"  {R}!{X} This field cannot be empty.")

def ask_yn(prompt):
    while True:
        ans = input(f"{Y}?{X} {prompt} {D}(y/n):{X} ").strip().lower()
        if ans in ("y", "yes"):
            return True
        if ans in ("n", "no"):
            return False
        print(f"  {R}!{X} Please type 'y' or 'n'.")

def mask_token(tok):
    if len(tok) <= 10:
        return "*" * len(tok)
    return f"{tok[:6]}...{tok[-4:]}"

def short_url(u):
    return u if len(u) <= 32 else f"{u[:14]}...{u[-14:]}"

def add_product_link(raw_url, urls, url_names):
    cleaned = clean_url(raw_url)
    if "firstcry.com" not in cleaned.lower():
        print(f"  {Y}!{X} Note: This does not look like a firstcry.com link.")
    if cleaned in urls:
        print(f"  {Y}!{X} Already added: {B}{url_names.get(cleaned, short_url(cleaned))}{X}\n")
        return False
    print(f"  {D}• Detecting product name...{X}", flush=True)
    final_url, pname = resolve_link_info(cleaned)
    if final_url in urls:
        print(f"  {Y}!{X} Already added: {B}{url_names.get(final_url, pname)}{X}\n")
        return False
    urls.append(final_url)
    url_names[final_url] = pname
    print(f"  {G}✓{X} Added link #{len(urls)}")
    print(f"    {B}Product:{X} {C}{pname}{X}")
    if final_url != raw_url:
        print(f"    {D}Cleaned: {short_url(final_url)}{X}")
    print()
    return True

cfg = dict(DEFAULTS)
cfg["alerts"] = {"telegram": dict(DEFAULTS["alerts"]["telegram"]), "termux": dict(DEFAULTS["alerts"]["termux"])}

header("STEP 1 OF 4  •  PINCODE", "Optional label for delivery alerts")
print(f"{D}Leave blank to track sitewide stock.{X}\n")
cfg["pincode"] = ask_pincode()

header("STEP 2 OF 4  •  HOT WHEELS", "Skip = All cars | Link = Selected")
print(f"{D}• Blank Enter   -> All Hot Wheels{X}")
print(f"{D}• FirstCry Link -> Only those car(s){X}\n")

urls = []
url_names = {}
first = input(f"{C}›{X} Specific Link {D}(Enter to skip){X}: ").strip()

if first:
    add_product_link(first, urls, url_names)

    while ask_yn("Another one to add?"):
        nxt_raw = ask_nonempty(f"Link #{len(urls) + 1}: ")
        add_product_link(nxt_raw, urls, url_names)

    cfg["search_queries"] = []
    cfg["search_urls"] = []
    cfg["must_contain"] = []
    cfg["only_if_name_has"] = []
    cfg["watch_urls"] = urls
else:
    cfg["search_queries"] = ["hot wheels"]
    cfg["must_contain"] = ["hot wheels", "hotwheels"]
    cfg["only_if_name_has"] = []
    cfg["watch_urls"] = []

header("STEP 3 OF 4  •  CHECK INTERVAL", "Choose how often to check stock")
print(f"{D}• 60  = 1 min   • 120 = 2 min{X}")
print(f"{D}• 180 = 3 min   • 300 = 5 min (safer){X}\n")

interval = ask_interval()
cfg["poll_interval_seconds"] = interval
cfg["jitter_seconds"] = calc_jitter(interval)

header("STEP 4 OF 4  •  TELEGRAM", "Enter bot details for alerts")
print(f"{D}1. @BotFather  -> /newbot -> Bot Token{X}")
print(f"{D}   (Press Start inside your new bot){X}")
print(f"{D}2. @userinfobot -> /start  -> User ID{X}\n")

tg_token = ask_nonempty("Bot Token (from @BotFather): ")
tg_chat = ask_nonempty("User ID   (Chat ID)        : ")

cfg["alerts"]["telegram"].update({
    "enabled": True,
    "bot_token": tg_token,
    "chat_id": str(tg_chat),
})

Path("config.yaml").write_text(
    yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True),
    encoding="utf-8",
)

header("SETUP COMPLETE", "Created by Riyanshu Sinh")
print(f"  {B}Pincode  :{X} {cfg['pincode'] or 'All India (not set)'}")
if urls:
    print(f"  {B}Mode     :{X} {G}{len(urls)} Specific Car(s) Only{X}")
    for i, u in enumerate(urls, 1):
        print(f"             {C}{i}. {url_names.get(u, short_url(u))}{X}")
        print(f"                {D}{short_url(u)}{X}")
else:
    print(f"  {B}Mode     :{X} {C}All Hot Wheels (Search){X}")
print(f"  {B}Interval :{X} Every {format_interval(interval)}")
print(f"  {B}Telegram :{X} {mask_token(tg_token)} | ID: {tg_chat}")
print()
print(f"{C}{'─' * (W + 2)}{X}")
print(f"  {B}1. Test Alert:{X}")
print(f"     {Y}python bot.py --test-alert{X}")
print()
print(f"  {B}2. Test Stock Check:{X}")
print(f"     {C}python bot.py --once{X}")
print()
print(f"  {B}3. Start Bot:{X}")
print(f"     {G}bash start.sh{X}")
print(f"{C}{'─' * (W + 2)}{X}\n")
PYEOF
python "$TMP_PY"
chmod +x start.sh 2>/dev/null || true

printf "%b?%b Send test alert and start now? %b(y/N):%b " "$YELLOW" "$RESET" "$DIM" "$RESET"
read -r RUN_NOW
if [ "$RUN_NOW" = "y" ] || [ "$RUN_NOW" = "Y" ]; then
    echo ""
    echo -e "${CYAN}==> Sending Telegram test alert...${RESET}"
    if python bot.py --test-alert; then
        echo ""
        echo -e "${GREEN}✓ Test successful! Starting bot...${RESET}"
        echo -e "${DIM}  (Created by Riyanshu Sinh | Ctrl+C to stop)${RESET}"
        sleep 1
        exec bash start.sh
    else
        echo ""
        echo -e "${RED}! Test alert failed. Check your Token/User ID.${RESET}"
        echo -e "${DIM}  Run setup again: bash setup.sh${RESET}"
        exit 1
    fi
fi
