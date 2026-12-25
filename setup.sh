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
import sys
from pathlib import Path
import yaml

B = "\033[1m"
D = "\033[2m"
C = "\033[36m"
G = "\033[32m"
Y = "\033[33m"
R = "\033[31m"
X = "\033[0m"
W = 40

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

cfg = dict(DEFAULTS)
cfg["alerts"] = {"telegram": dict(DEFAULTS["alerts"]["telegram"]), "termux": dict(DEFAULTS["alerts"]["termux"])}

header("STEP 1 OF 4  •  PINCODE", "Optional label for delivery alerts")
print(f"{D}Leave blank to track sitewide stock.{X}\n")
cfg["pincode"] = ask_pincode()

header("STEP 2 OF 4  •  HOT WHEELS", "Skip = All cars | Link = Selected")
print(f"{D}• Blank Enter   -> All Hot Wheels{X}")
print(f"{D}• FirstCry Link -> Only those car(s){X}\n")

urls = []
first = input(f"{C}›{X} Specific Link {D}(Enter to skip){X}: ").strip()

if first:
    if "firstcry.com" not in first.lower():
        print(f"  {Y}!{X} Note: This does not look like a firstcry.com link.")
    urls.append(first)
    print(f"  {G}✓{X} Added link #1\n")

    while ask_yn("Another one to add?"):
        nxt = ask_nonempty(f"Link #{len(urls) + 1}: ")
        if nxt in urls:
            print(f"  {Y}!{X} This link is already added.")
            continue
        if "firstcry.com" not in nxt.lower():
            print(f"  {Y}!{X} Note: This does not look like a firstcry.com link.")
        urls.append(nxt)
        print(f"  {G}✓{X} Added link #{len(urls)}\n")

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
        print(f"             {D}{i}. {short_url(u)}{X}")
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
