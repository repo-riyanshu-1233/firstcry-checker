# FirstCry Hot Wheels Stock Alert Bot

> Created by **Riyanshu Sinh**

A lightweight Android (**Termux**) watcher that checks **FirstCry** for Hot Wheels stock at your chosen interval (default 3 minutes) and sends **Telegram** alerts when new cars appear or come back in stock. No personal tokens, IDs, or cookies are stored in this repository.

( NOTE : READ IT CAREFULLY FOR PERFECT WORKING) 

## Quick Setup (Termux)

Tap the **copy icon** on the top-right corner of the code block and paste it into Termux:

```bash
pkg update -y && pkg install -y git python curl && git clone https://github.com/repo-riyanshu-1233/firstcry-checker.git ~/firstcry-checker && cd ~/firstcry-checker && chmod +x setup.sh start.sh && bash setup.sh
```

> **Note:** Keep `git clone` and the repository URL on the **same line** when copying on mobile.

During setup:
1. **Pincode (optional)** — Enter a 6-digit pincode label or press **Enter** to skip.
2. **Hot Wheels Link(s)** — Press **Enter** to track all Hot Wheels search results, or paste a FirstCry product URL (**NOT FROM APP, COPY URL FROM FIRSTCRY WEBSITE AND COPY THE WEB URL THEN PASTE IT TO THE BOT** )and use `Another one to add? (y/n)` to track only selected car(s).
3. **Check Interval** — Enter how often to check stock in seconds (e.g., `120` = 2 min, `180` = 3 min default, `300` = 5 min; minimum `60`s).
4. **Telegram Details** — Enter your Bot Token (`@BotFather`, press **Start** in your bot) and User ID (`@userinfobot`).

## Test & Run

**Send test alert:**
```bash
python bot.py --test-alert
```

**Run one stock check:**
```bash
python bot.py --once
```

**Start background bot:**
```bash
bash start.sh
```

If `--once` reports `0 matching items`, `UNKNOWN`, or HTTP `403`:

```bash
python bot.py --once --dump
```

This saves the raw page HTML under `dumps/` (ignored by Git) so selectors or browser cookies (`raw_cookie` in `config.yaml`) can be tuned.

## Rate Limit Protection

If FirstCry blocks or rate-limits requests (HTTP `403`, `429`, `503`, or Cloudflare), the bot displays **`Rate limit! Please increase time intervals.`**, sends a Telegram warning, and gives you 60 seconds to type a new interval right in Termux (saved automatically to `config.yaml`). If you do not enter a value, it keeps the current interval and applies a safe cooldown before the next check.

## Useful Commands

**Live logs:**
```bash
tail -f ~/firstcry-checker/bot.log
```

**Reconfigure:**
```bash
bash setup.sh
```

**Update repo:**
```bash
cd ~/firstcry-checker && git pull
```

- **Stop bot:** Press `Ctrl + C`
- **Keep alive:** Set Termux Battery to **Unrestricted**, enable **Autostart**, lock Termux in Recents, and minimize with **Home**.

## Privacy

`config.yaml`, `state.json`, `bot.log`, and `dumps/` are excluded via `.gitignore`. Never commit or share your Telegram token or `raw_cookie`.
