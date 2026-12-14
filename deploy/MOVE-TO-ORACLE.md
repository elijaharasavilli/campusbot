# Move CampusBot from Render to your Oracle server (about 20 minutes)

Why: Render's free plan sleeps after 15 minutes without visitors and gives 750 hours a month for all your services.
On the Oracle server CampusBot runs 24/7 in Telegram "polling" mode: no web address, no keep-awake pings, timed
messages (bus, seats, fees, the morning brief) always go out on time. The database stays the same (Neon), so every
file, student and setting stays exactly as it is.

## 1. Copy your settings from Render (phone or laptop)
Render dashboard → **campusbot** service → **Environment**. Keep this page open; you need these values:
`TELEGRAM_BOT_TOKEN`, `ADMIN_IDS`, `DATABASE_URL`, `COLLEGE_NAME`, `GEMINI_API_KEY`, `GROQ_API_KEY`
(and any other key you added yourself). Don't copy `WEBHOOK_URL` or `WEBHOOK_SECRET`.

## 2. Stop the Render copy first
Render → campusbot → **Settings** → **Suspend Web Service**.
Two copies of the bot at the same time fight over Telegram's messages, so the Render one stops first.
(Keep it suspended for a few days; delete it once the Oracle one has run fine for a week.)

## 3. Log in to the Oracle server (laptop, PowerShell)
The same key and server as the AutoReel cloud server:
```powershell
ssh -i C:\Users\Dell\.ssh\autoreel-cloud ubuntu@YOUR-ORACLE-IP
```

## 4. Install (inside the server, one line at a time)
```bash
curl -fsSL https://raw.githubusercontent.com/elijaharasavilli/campusbot/main/deploy/oracle-install.sh -o campusbot-install.sh
bash campusbot-install.sh
```
The first run installs everything and stops at: **"Now fill in your settings"**. Then:
```bash
nano ~/campusbot/.env
```
Paste each value after its `=` (no spaces, no quotes). Save with **Ctrl+O**, **Enter**, exit with **Ctrl+X**. Then:
```bash
bash campusbot-install.sh
```
It ends with **"CampusBot is running."** Leave the server with `exit`.

## 5. Check on Telegram
- Send `/start` to the bot: it answers right away (no 50 second wake-up any more).
- `/jobs` shows the scheduled messages.

## 6. Clean up
- cron-job.org: delete the **CampusBot keep awake** job (not needed any more).
- AID stays on Render and can now stay awake all month on its own.

## Everyday commands (inside the server)
| What | Command |
|---|---|
| See what the bot is doing | `journalctl -u campusbot -f` (Ctrl+C to stop watching) |
| Restart it | `sudo systemctl restart campusbot` |
| Update to the newest code on GitHub | `bash campusbot-install.sh` |
| Stop it | `sudo systemctl stop campusbot` |

If something goes wrong, `journalctl -u campusbot -n 50 --no-pager` shows the last 50 lines: send a photo of it.
