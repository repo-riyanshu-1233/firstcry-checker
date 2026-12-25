import argparse
import hashlib
import json
import os
import random
import re
import select
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus, unquote, urljoin, urlparse, urlsplit, urlunsplit

import requests
import yaml
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.yaml"
STATE_PATH = BASE_DIR / "state.json"
DUMP_DIR = BASE_DIR / "dumps"

STOP_REQUESTED = False

BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
RESET = "\033[0m"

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
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "en-IN,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}

BLOCK_MARKERS = (
    "cf-browser-verification",
    "attention required! | cloudflare",
    "verify you are human",
    "access denied",
    "enable javascript and cookies",
    "bot protection",
    "captcha-delivery",
    "too many requests",
    "rate limit",
)

OOS_PHRASES = (
    "out of stock",
    "currently unavailable",
    "sold out",
    "notify me",
    "stock over",
    "temporarily unavailable",
)

IN_STOCK_PHRASES = (
    "add to cart",
    "buy now",
    "go to cart",
    "in stock",
)


def log(msg):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def format_interval(seconds):
    mins = seconds / 60.0
    if float(mins).is_integer():
        return f"{seconds}s ({int(mins)} min)"
    return f"{seconds}s ({mins:.1f} min)"


def calc_jitter(interval):
    return min(20, max(5, interval // 12))


def handle_stop(signum, frame):
    global STOP_REQUESTED
    STOP_REQUESTED = True
    log(f"Stop signal received ({signum}). Exiting cleanly...")


def load_config():
    if not CONFIG_PATH.exists():
        raise FileNotFoundError("config.yaml not found. Run: bash setup.sh")
    data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("config.yaml must contain a YAML mapping.")
    return data


def save_config(cfg):
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(
        yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    os.replace(tmp, CONFIG_PATH)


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


def clean_url_list(urls, keep_query=False):
    cleaned = []
    seen = set()
    for raw in urls or []:
        u = clean_url(str(raw), keep_query=keep_query)
        if u and u not in seen:
            seen.add(u)
            cleaned.append(u)
    return cleaned


def normalize_config_urls(cfg):
    changed = False
    for key, keep_query in (("watch_urls", False), ("search_urls", True)):
        if key in cfg and isinstance(cfg.get(key), list):
            orig = [str(u) for u in cfg[key]]
            new = clean_url_list(orig, keep_query=keep_query)
            if new != orig:
                cfg[key] = new
                changed = True
    return changed


def load_state():
    if not STATE_PATH.exists():
        return {"items": {}, "consecutive_failures": 0, "failure_alerted": False, "rate_limit_alerted": False}
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError
        data.setdefault("items", {})
        data.setdefault("consecutive_failures", 0)
        data.setdefault("failure_alerted", False)
        data.setdefault("rate_limit_alerted", False)
        return data
    except Exception:
        return {"items": {}, "consecutive_failures": 0, "failure_alerted": False, "rate_limit_alerted": False}


def save_state(state):
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def build_headers(cfg):
    headers = dict(DEFAULT_HEADERS)
    raw_cookie = str(cfg.get("raw_cookie") or "").strip()
    if raw_cookie:
        headers["Cookie"] = raw_cookie
    custom = cfg.get("custom_headers") or {}
    if isinstance(custom, dict):
        for k, v in custom.items():
            if k and v is not None:
                headers[str(k)] = str(v)
    return headers


def save_dump(label, text):
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", label)[:40]
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = DUMP_DIR / f"{ts}_{safe}.html"
    path.write_text(text, encoding="utf-8", errors="replace")
    return path


def is_blocked_html(status_code, html):
    if status_code in (403, 429, 503):
        return True
    low = (html or "").lower()
    if len(low) < 1200 and any(m in low for m in BLOCK_MARKERS):
        return True
    if any(m in low for m in ("cf-browser-verification", "attention required! | cloudflare", "verify you are human")):
        return True
    return False


def fetch_with_requests(session, url, headers, timeout):
    resp = session.get(url, headers=headers, timeout=timeout, allow_redirects=True)
    return resp.status_code, resp.text, str(resp.url)


def fetch_with_curl(url, headers, timeout):
    cmd = [
        "curl",
        "-sS",
        "-L",
        "--max-time",
        str(timeout),
        "-w",
        "\n__STATUS__:%{http_code}\n__URL__:%{url_effective}",
    ]
    for k, v in headers.items():
        cmd.extend(["-H", f"{k}: {v}"])
    cmd.append(url)
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 5)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or f"curl exited {res.returncode}")
    body = res.stdout
    m_stat = re.search(r"\n__STATUS__:(\d+)\s*\n__URL__:(.*)$", body, re.DOTALL)
    if not m_stat:
        return 200, body, url
    status = int(m_stat.group(1))
    final_url = m_stat.group(2).strip() or url
    html = body[: m_stat.start()]
    return status, html, final_url


def fetch_html(session, url, cfg):
    headers = build_headers(cfg)
    timeout = int(cfg.get("request_timeout_seconds") or 25)
    mode = str(cfg.get("http_client") or "auto").lower()

    if mode == "curl":
        status, html, final_url = fetch_with_curl(url, headers, timeout)
    else:
        status, html, final_url = fetch_with_requests(session, url, headers, timeout)
        if mode == "auto" and is_blocked_html(status, html):
            try:
                status, html, final_url = fetch_with_curl(url, headers, timeout)
            except Exception:
                pass

    return status, html, final_url


def product_id_from_url(url):
    path = urlparse(url).path
    m = re.search(r"/(\d{6,})(?:/|$)", path)
    if m:
        return f"fc_{m.group(1)}"
    m2 = re.search(r"[?&](?:pid|prid)=(\d+)", url, re.I)
    if m2:
        return f"fc_{m2.group(1)}"
    digest = hashlib.sha1(clean_url(url).encode("utf-8")).hexdigest()[:12]
    return f"fc_{digest}"


def parse_price(text):
    if text is None:
        return None
    s = str(text).replace(",", "")
    m = re.search(r"(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d{1,2})?)", s, re.I)
    if not m:
        return None
    try:
        val = float(m.group(1))
        if val <= 0:
            return None
        return int(val) if val.is_integer() else round(val, 2)
    except ValueError:
        return None


def iter_jsonld_objects(soup):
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
                yield obj
                graph = obj.get("@graph")
                if isinstance(graph, list):
                    stack.extend(graph)
            elif isinstance(obj, list):
                stack.extend(obj)


def availability_to_bool(val):
    s = str(val or "").lower()
    if any(k in s for k in ("instock", "in_stock", "in stock", "limitedavailability", "onlineonly")):
        return True
    if any(k in s for k in ("outofstock", "out_of_stock", "out of stock", "soldout", "discontinued", "unavailable")):
        return False
    return None


def extract_jsonld_product(soup):
    for obj in iter_jsonld_objects(soup):
        otype = obj.get("@type")
        types = otype if isinstance(otype, list) else [otype]
        if not any(str(t).lower() == "product" for t in types):
            continue
        name = str(obj.get("name") or "").strip()
        offers = obj.get("offers")
        offer_list = offers if isinstance(offers, list) else ([offers] if isinstance(offers, dict) else [])
        price = None
        in_stock = None
        for off in offer_list:
            if not isinstance(off, dict):
                continue
            if price is None:
                price = parse_price(off.get("price") or off.get("lowPrice"))
            avail = availability_to_bool(off.get("availability"))
            if avail is True:
                in_stock = True
            elif avail is False and in_stock is None:
                in_stock = False
        sku = str(obj.get("sku") or obj.get("productID") or "").strip()
        return {"name": name, "price": price, "in_stock": in_stock, "sku": sku}
    return None


def detect_stock_from_dom(soup):
    priority_nodes = soup.select(
        "button, a, [class*='stock' i], [id*='stock' i], "
        "[class*='cart' i], [id*='cart' i], [class*='notify' i], "
        "[class*='sold' i], [class*='oos' i]"
    )
    texts = []
    for node in priority_nodes:
        t = " ".join(node.get_text(" ", strip=True).split()).lower()
        if t and len(t) <= 80:
            texts.append((node, t))

    for node, t in texts:
        if any(p in t for p in OOS_PHRASES):
            if "add to cart" not in t:
                return False

    for node, t in texts:
        if any(p in t for p in IN_STOCK_PHRASES):
            disabled = node.has_attr("disabled") or "disabled" in " ".join(node.get("class") or []).lower()
            if not disabled and "out of stock" not in t:
                return True

    page_text = " ".join(soup.get_text(" ", strip=True).split()).lower()
    if any(p in page_text for p in ("out of stock", "currently unavailable", "sold out")):
        if "add to cart" not in page_text:
            return False
    return None


def parse_product_page(html, url):
    soup = BeautifulSoup(html, "html.parser")
    jld = extract_jsonld_product(soup) or {}

    name = jld.get("name") or ""
    if not name:
        og_t = soup.find("meta", property="og:title")
        if og_t and og_t.get("content"):
            name = og_t["content"].strip()
    if not name:
        h1 = soup.find("h1")
        if h1:
            name = " ".join(h1.get_text(" ", strip=True).split())
    if not name and soup.title:
        name = soup.title.get_text(" ", strip=True)
    name = re.sub(r"\s*[-|]\s*firstcry.*$", "", name, flags=re.I).strip()

    price = jld.get("price")
    if price is None:
        m_price = soup.find("meta", property="product:price:amount")
        if m_price and m_price.get("content"):
            price = parse_price(m_price["content"])
    if price is None:
        pnode = soup.select_one("[class*='price' i], [id*='price' i]")
        if pnode:
            price = parse_price(pnode.get_text(" ", strip=True))

    in_stock = jld.get("in_stock")
    if in_stock is None:
        m_avail = soup.find("meta", property="product:availability")
        if m_avail and m_avail.get("content"):
            in_stock = availability_to_bool(m_avail["content"])
    if in_stock is None:
        in_stock = detect_stock_from_dom(soup)

    pid = f"fc_{jld['sku']}" if jld.get("sku") else product_id_from_url(url)
    return {
        "id": pid,
        "name": name or product_name_from_url(url) or "FirstCry Product",
        "price": price,
        "in_stock": in_stock,
        "url": clean_url(url),
    }


def matches_filters(name, cfg):
    low = (name or "").lower()
    must = [str(x).lower().strip() for x in (cfg.get("must_contain") or []) if str(x).strip()]
    if must and not any(k in low for k in must):
        return False
    only = [str(x).lower().strip() for x in (cfg.get("only_if_name_has") or []) if str(x).strip()]
    if only and not any(k in low for k in only):
        return False
    return True


def parse_search_page(html, base_url, cfg):
    soup = BeautifulSoup(html, "html.parser")
    items = {}

    for obj in iter_jsonld_objects(soup):
        otype = obj.get("@type")
        types = otype if isinstance(otype, list) else [otype]
        if any(str(t).lower() == "itemlist" for t in types):
            for el in obj.get("itemListElement") or []:
                prod = el.get("item") if isinstance(el, dict) else None
                if not isinstance(prod, dict):
                    continue
                purl = str(prod.get("url") or el.get("url") or "").strip()
                pname = str(prod.get("name") or "").strip()
                if not purl or not pname:
                    continue
                full_url = clean_url(urljoin(base_url, purl))
                if not matches_filters(pname, cfg):
                    continue
                offers = prod.get("offers") if isinstance(prod.get("offers"), dict) else {}
                price = parse_price(offers.get("price"))
                in_stock = availability_to_bool(offers.get("availability"))
                if in_stock is None:
                    in_stock = True
                pid = product_id_from_url(full_url)
                items[pid] = {
                    "id": pid,
                    "name": pname,
                    "price": price,
                    "in_stock": in_stock,
                    "url": full_url,
                }

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith("#") or href.lower().startswith("javascript:"):
            continue
        full_url = clean_url(urljoin(base_url, href))
        if "firstcry.com" not in full_url.lower():
            continue
        if "product-detail" not in full_url.lower() and not re.search(r"/\d{6,}(?:/|$)", full_url):
            continue

        title = (a.get("title") or " ".join(a.get_text(" ", strip=True).split())).strip()
        if not title:
            img = a.find("img")
            if img and img.get("alt"):
                title = img["alt"].strip()

        card = a
        for _ in range(4):
            parent = card.parent
            if not parent or parent.name in ("body", "html", "main"):
                break
            ptxt = " ".join(parent.get_text(" ", strip=True).split())
            if len(ptxt) > 600:
                break
            card = parent
            if ("₹" in ptxt or "rs" in ptxt.lower()) and len(ptxt) >= 20:
                break

        card_text = " ".join(card.get_text(" ", strip=True).split())
        if not title and card_text:
            title = card_text[:90]
        if not matches_filters(title, cfg):
            continue

        pid = product_id_from_url(full_url)
        if pid in items:
            if not items[pid]["price"]:
                items[pid]["price"] = parse_price(card_text)
            continue

        low_card = card_text.lower()
        in_stock = not any(p in low_card for p in OOS_PHRASES)

        items[pid] = {
            "id": pid,
            "name": title[:140],
            "price": parse_price(card_text),
            "in_stock": in_stock,
            "url": full_url,
        }

    return list(items.values())


def send_telegram(cfg, text):
    tg = (cfg.get("alerts") or {}).get("telegram") or {}
    if not tg.get("enabled"):
        return False
    token = str(tg.get("bot_token") or "").strip()
    chat_id = str(tg.get("chat_id") or "").strip()
    if not token or not chat_id:
        raise RuntimeError("Telegram bot_token or chat_id missing in config.yaml")
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    resp = requests.post(
        url,
        json={"chat_id": chat_id, "text": text, "disable_web_page_preview": False},
        timeout=20,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Telegram API error {resp.status_code}: {resp.text[:200]}")
    return True


def send_termux_notification(cfg, title, body):
    tm = (cfg.get("alerts") or {}).get("termux") or {}
    if not tm.get("enabled"):
        return False
    try:
        subprocess.run(
            ["termux-notification", "--title", title, "--content", body],
            check=False,
            timeout=10,
        )
        return True
    except Exception:
        return False


def send_alert(cfg, title, body):
    sent = False
    full_text = f"{title}\n\n{body}"
    if send_telegram(cfg, full_text):
        sent = True
    if send_termux_notification(cfg, title, body):
        sent = True
    return sent


def format_item_alert(item, tag, pincode):
    price_str = f"Rs. {item['price']}" if item.get("price") is not None else "Check link"
    pin_line = f"\nPincode: {pincode}" if pincode else ""
    title = f"FirstCry Alert: {tag}"
    body = f"{item['name']}\nPrice: {price_str}{pin_line}\n{item['url']}"
    return title, body


def read_line_timeout(timeout_sec):
    deadline = time.time() + timeout_sec
    while not STOP_REQUESTED and time.time() < deadline:
        remaining = min(1.0, max(0.05, deadline - time.time()))
        try:
            ready, _, _ = select.select([sys.stdin], [], [], remaining)
        except (ValueError, OSError):
            return None
        if ready:
            line = sys.stdin.readline()
            if line == "":
                return None
            return line.strip()
    return None


def prompt_new_interval(cfg, current_interval, wait_seconds=60):
    print("")
    print(f"{RED}{BOLD}╭────────────────────────────────────────╮{RESET}")
    print(f"{RED}{BOLD}│{RESET}{YELLOW}{BOLD}    Rate limit! Please increase time    {RESET}{RED}{BOLD}│{RESET}")
    print(f"{RED}{BOLD}│{RESET}{YELLOW}{BOLD}               intervals.               {RESET}{RED}{BOLD}│{RESET}")
    print(f"{RED}{BOLD}╰────────────────────────────────────────╯{RESET}")
    print(f"  {CYAN}›{RESET} Current interval: {BOLD}{format_interval(current_interval)}{RESET}")

    if not sys.stdin.isatty():
        print(f"  {DIM}Run 'bash setup.sh' to set a higher interval.{RESET}\n", flush=True)
        return current_interval, False

    deadline = time.time() + wait_seconds
    while not STOP_REQUESTED and time.time() < deadline:
        remaining = max(1, int(deadline - time.time()))
        print(
            f"{YELLOW}?{RESET} New interval in seconds {DIM}(min 60, Enter to keep, {remaining}s){RESET}: ",
            end="",
            flush=True,
        )
        raw = read_line_timeout(remaining)
        if STOP_REQUESTED:
            return current_interval, False
        if raw is None:
            print("")
            log(f"No input received. Keeping current interval: {format_interval(current_interval)}")
            return current_interval, False
        if raw == "" or raw.lower() in ("n", "no"):
            log(f"Keeping current interval: {format_interval(current_interval)}")
            return current_interval, False
        try:
            new_val = int(raw)
        except ValueError:
            print(f"  {RED}!{RESET} Enter a valid number in seconds (e.g. 240 or 300).", flush=True)
            continue
        if new_val < 60:
            print(f"  {RED}!{RESET} Minimum allowed interval is 60 seconds.", flush=True)
            continue
        cfg["poll_interval_seconds"] = new_val
        cfg["jitter_seconds"] = calc_jitter(new_val)
        save_config(cfg)
        print(f"  {GREEN}✓{RESET} Interval updated to {BOLD}{format_interval(new_val)}{RESET} and saved.", flush=True)
        if new_val <= current_interval:
            print(f"  {YELLOW}!{RESET} Tip: Set higher than {current_interval}s if rate limit continues.", flush=True)
        print("", flush=True)
        return new_val, True

    print("")
    log(f"Keeping current interval: {format_interval(current_interval)}")
    return current_interval, False


def run_check_cycle(session, cfg, dump=False):
    found = {}
    errors = []
    blocked = False
    watch_urls = clean_url_list(cfg.get("watch_urls") or [], keep_query=False)
    search_queries = [str(q).strip() for q in (cfg.get("search_queries") or []) if str(q).strip()]
    search_urls = clean_url_list(cfg.get("search_urls") or [], keep_query=True)

    for idx, url in enumerate(watch_urls, 1):
        try:
            status, html, final_url = fetch_html(session, url, cfg)
            if dump:
                p = save_dump(f"watch_{idx}", html)
                log(f"Saved HTML dump: {p.name} (HTTP {status})")
            if is_blocked_html(status, html):
                blocked = True
                p = save_dump(f"blocked_watch_{idx}", html)
                errors.append(f"HTTP {status} / blocked on watch link #{idx} (saved {p.name})")
                continue
            item = parse_product_page(html, final_url)
            found[item["id"]] = item
        except Exception as exc:
            errors.append(f"Watch link #{idx} error: {exc}")

    targets = list(search_urls)
    for q in search_queries:
        targets.append(f"https://www.firstcry.com/search?q={quote_plus(q)}")

    for idx, url in enumerate(targets, 1):
        try:
            status, html, final_url = fetch_html(session, url, cfg)
            if dump:
                p = save_dump(f"search_{idx}", html)
                log(f"Saved HTML dump: {p.name} (HTTP {status})")
            if is_blocked_html(status, html):
                blocked = True
                p = save_dump(f"blocked_search_{idx}", html)
                errors.append(f"HTTP {status} / blocked on search #{idx} (saved {p.name})")
                continue
            parsed = parse_search_page(html, final_url, cfg)
            if not parsed and dump:
                p = save_dump(f"empty_search_{idx}", html)
                log(f"0 matching items on search #{idx} (saved {p.name})")
            for item in parsed:
                found[item["id"]] = item
        except Exception as exc:
            errors.append(f"Search #{idx} error: {exc}")

    return list(found.values()), errors, blocked


def process_state(items, state, cfg, warmup_until):
    now = time.time()
    min_oos_sec = float(cfg.get("min_out_of_stock_minutes") or 15) * 60.0
    gone_sec = float(cfg.get("gone_minutes") or 180) * 60.0
    is_search_mode = bool(cfg.get("search_queries") or cfg.get("search_urls"))
    pincode = str(cfg.get("pincode") or "").strip()

    store = state["items"]
    alerts_to_send = []
    seen_ids = set()

    for item in items:
        pid = item["id"]
        seen_ids.add(pid)
        stock = item["in_stock"]
        if stock is None:
            continue

        prev = store.get(pid)
        if prev is None:
            store[pid] = {
                "name": item["name"],
                "url": item["url"],
                "price": item["price"],
                "in_stock": stock,
                "last_seen": now,
                "last_oos_at": None if stock else now,
            }
            if stock and now >= warmup_until and is_search_mode:
                alerts_to_send.append(format_item_alert(item, "NEW IN STOCK", pincode))
            continue

        was_in_stock = bool(prev.get("in_stock"))
        last_oos_at = prev.get("last_oos_at")

        if stock and not was_in_stock:
            oos_elapsed = (now - last_oos_at) if last_oos_at else min_oos_sec
            if now >= warmup_until and oos_elapsed >= min_oos_sec:
                alerts_to_send.append(format_item_alert(item, "BACK IN STOCK", pincode))
            last_oos_at = None
        elif not stock and was_in_stock:
            last_oos_at = now
        elif not stock and last_oos_at is None:
            last_oos_at = now

        store[pid] = {
            "name": item["name"],
            "url": item["url"],
            "price": item["price"],
            "in_stock": stock,
            "last_seen": now,
            "last_oos_at": last_oos_at,
        }

    stale_ids = [
        pid
        for pid, entry in store.items()
        if pid not in seen_ids and (now - float(entry.get("last_seen") or 0)) > gone_sec
    ]
    for pid in stale_ids:
        store.pop(pid, None)

    return alerts_to_send


def print_once_report(items, errors):
    if errors:
        for e in errors:
            log(f"ERROR: {e}")
    if not items:
        log("0 matching items found.")
        return
    in_cnt = sum(1 for i in items if i["in_stock"] is True)
    oos_cnt = sum(1 for i in items if i["in_stock"] is False)
    unk_cnt = sum(1 for i in items if i["in_stock"] is None)
    log(f"Found {len(items)} item(s) | In Stock: {in_cnt} | Out of Stock: {oos_cnt} | Unknown: {unk_cnt}")
    for i, item in enumerate(items, 1):
        status = "IN STOCK" if item["in_stock"] is True else ("OUT OF STOCK" if item["in_stock"] is False else "UNKNOWN")
        price = f"Rs. {item['price']}" if item["price"] is not None else "N/A"
        print(f"  {i}. [{status}] {item['name']} ({price})")
        print(f"     {item['url']}")


def main():
    parser = argparse.ArgumentParser(description="FirstCry Hot Wheels Stock Checker")
    parser.add_argument("--test-alert", action="store_true", help="Send a test alert and exit")
    parser.add_argument("--once", action="store_true", help="Run a single stock check and exit")
    parser.add_argument("--dump", action="store_true", help="Save fetched HTML pages to dumps/")
    args = parser.parse_args()

    cfg = load_config()
    if normalize_config_urls(cfg):
        save_config(cfg)
        log("Cleaned tracking parameters from URL(s) in config.yaml.")

    interval = max(60, int(cfg.get("poll_interval_seconds") or 180))
    jitter = max(0, int(cfg.get("jitter_seconds") if cfg.get("jitter_seconds") is not None else calc_jitter(interval)))
    watch_urls = clean_url_list(cfg.get("watch_urls") or [], keep_query=False)
    watch_names = [product_name_from_url(u) or u for u in watch_urls]

    if args.test_alert:
        pin = str(cfg.get("pincode") or "").strip()
        if watch_urls and not cfg.get("search_queries"):
            tracking = "\n" + "\n".join(f"• {nm}" for nm in watch_names)
            mode = f"{len(watch_urls)} specific link(s){tracking}"
        else:
            mode = "All Hot Wheels search"
        ok = send_alert(
            cfg,
            "FirstCry Bot Test Alert",
            (
                f"Your Termux stock watcher is working!\n"
                f"Mode: {mode}\n"
                f"Interval: {format_interval(interval)}\n"
                f"Pincode: {pin or 'All India'}"
            ),
        )
        if not ok:
            raise RuntimeError("No alert channel enabled in config.yaml")
        log("Test alert sent successfully.")
        return

    session = requests.Session()

    if args.once:
        items, errors, blocked = run_check_cycle(session, cfg, dump=args.dump)
        print_once_report(items, errors)
        if blocked:
            prompt_new_interval(cfg, interval, wait_seconds=60)
        return

    signal.signal(signal.SIGINT, handle_stop)
    signal.signal(signal.SIGTERM, handle_stop)

    warmup_min = float(cfg.get("warmup_minutes") or 10)
    fail_threshold = max(1, int(cfg.get("failure_alert_threshold") or 5))

    state = load_state()
    warmup_until = time.time() + (warmup_min * 60.0)
    mode_label = "specific links" if (watch_urls and not cfg.get("search_queries")) else "search + links"
    log(f"Bot started ({mode_label}). Interval: {format_interval(interval)} (+0..{jitter}s jitter). Warmup: {warmup_min:.0f}m.")
    for i, nm in enumerate(watch_names, 1):
        log(f"  Tracking #{i}: {nm}")

    while not STOP_REQUESTED:
        t0 = time.time()
        items, errors, blocked = run_check_cycle(session, cfg, dump=args.dump)
        elapsed = time.time() - t0
        extra_cooldown = 0

        if blocked:
            if not state.get("rate_limit_alerted"):
                try:
                    send_alert(
                        cfg,
                        "FirstCry Bot Rate Limit",
                        (
                            "Rate limit! Please increase time intervals.\n"
                            f"Current interval: {format_interval(interval)}\n"
                            f"Error: {errors[0] if errors else 'Blocked response'}"
                        ),
                    )
                    state["rate_limit_alerted"] = True
                except Exception as exc:
                    log(f"Failed to send rate-limit alert: {exc}")
            new_interval, updated = prompt_new_interval(cfg, interval, wait_seconds=60)
            if updated:
                interval = new_interval
                jitter = int(cfg.get("jitter_seconds") or calc_jitter(interval))
                state["rate_limit_alerted"] = False
            else:
                extra_cooldown = max(interval, 300) - interval
        elif items:
            state["rate_limit_alerted"] = False

        if errors and not items:
            state["consecutive_failures"] = int(state.get("consecutive_failures") or 0) + 1
            log(f"Check failed ({state['consecutive_failures']}/{fail_threshold}): {errors[0]}")
            if not blocked and state["consecutive_failures"] >= fail_threshold and not state.get("failure_alerted"):
                try:
                    send_alert(
                        cfg,
                        "FirstCry Bot Warning",
                        f"Failed {state['consecutive_failures']} checks in a row.\nLast error: {errors[0]}",
                    )
                    state["failure_alerted"] = True
                except Exception as exc:
                    log(f"Failed to send warning alert: {exc}")
        else:
            state["consecutive_failures"] = 0
            state["failure_alerted"] = False
            in_cnt = sum(1 for i in items if i["in_stock"] is True)
            oos_cnt = sum(1 for i in items if i["in_stock"] is False)
            unk_cnt = sum(1 for i in items if i["in_stock"] is None)
            extra = f" | warnings: {len(errors)}" if errors else ""
            log(f"Checked {len(items)} item(s) | In Stock: {in_cnt} | OOS: {oos_cnt} | Unknown: {unk_cnt}{extra} ({elapsed:.1f}s)")
            for item in items:
                status = "IN STOCK" if item["in_stock"] is True else ("OUT OF STOCK" if item["in_stock"] is False else "UNKNOWN")
                price = f"Rs. {item['price']}" if item["price"] is not None else "N/A"
                log(f"  - [{status}] {item['name']} ({price})")
            for title, body in process_state(items, state, cfg, warmup_until):
                try:
                    send_alert(cfg, title, body)
                    log(f"Alert sent: {title}")
                except Exception as exc:
                    log(f"Alert error: {exc}")

        save_state(state)

        if STOP_REQUESTED:
            break

        sleep_for = interval + extra_cooldown + random.randint(0, jitter)
        note = " (rate-limit cooldown)" if extra_cooldown > 0 else ""
        log(f"Next check in {sleep_for}s ({sleep_for / 60:.1f} min){note}")
        end_sleep = time.time() + sleep_for
        while not STOP_REQUESTED and time.time() < end_sleep:
            time.sleep(min(1.0, max(0.1, end_sleep - time.time())))


if __name__ == "__main__":
    main()
