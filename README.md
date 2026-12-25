# FirstCry Hot Wheels Stock Alert Bot

> Created by **Riyanshu Sinh**

A lightweight Android (**Termux**) watcher that checks **FirstCry** for Hot Wheels stock every 5 minutes and sends **Telegram** alerts when new cars appear or come back in stock. No personal tokens, IDs, or cookies are stored in this repository.

## Quick Setup (Termux)

```bash
pkg update -y && pkg install -y git
git clone [https://github.com/repo-riyanshu-1233/firstcry-checker.git](https://github.com/repo-riyanshu-1233/firstcry-checker.git) ~/firstcry-checker
cd ~/firstcry-checker
bash setup.sh
```

During setup:
1. **Pincode (optional)** — Enter a 6-digit pincode label or press **Enter** to skip.
2. **Hot Wheels Link(s)** — Press **Enter** to track all Hot Wheels search results, or paste a FirstCry product URL and use `Another one to add? (y/n)` to track only selected car(s).
3. **Telegram Details** — Enter your Bot Token (`@BotFather`, press **Start** in your bot) and User ID (`@userinfobot`).

## Test & Run

```bash
python bot.py --test-alert
python bot.py --once
bash start.sh
```

If `--once` reports `0 matching items`, `UNKNOWN`, or HTTP `403`:

```bash
python bot.py --once --dump
```

This saves the raw page HTML under `dumps/` (ignored by Git) so selectors or browser cookies (`raw_cookie` in `config.yaml`) can be tuned.

## Useful Commands

- **Live logs:** `tail -f ~/firstcry-checker/bot.log`
- **Stop bot:** Press `Ctrl + C`
- **Reconfigure:** `bash setup.sh`
- **Keep alive:** Set Termux Battery to **Unrestricted**, enable **Autostart**, lock Termux in Recents, and minimize with **Home**.

## Privacy

`config.yaml`, `state.json`, `bot.log`, and `dumps/` are excluded via `.gitignore`. Never commit or share your Telegram token or `raw_cookie`.
