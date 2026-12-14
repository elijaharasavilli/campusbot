#!/usr/bin/env bash
# CampusBot on an always-on Ubuntu server (for example the Oracle Cloud free server).
# Telegram "polling" mode: no web address, no keep-awake pings, never sleeps.
#
#   curl -fsSL https://raw.githubusercontent.com/elijaharasavilli/campusbot/main/deploy/oracle-install.sh -o campusbot-install.sh
#   bash campusbot-install.sh
#
# The first run makes ~/campusbot/.env for you to fill in. Run it again after that, and any time to update.
set -euo pipefail

REPO="${1:-https://github.com/elijaharasavilli/campusbot.git}"
APP="$HOME/campusbot"

echo "== 1/6 System packages"
sudo apt-get update -y -qq
sudo apt-get install -y -qq git python3 python3-venv >/dev/null
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "Python 3.11 or newer is needed. Use Ubuntu 24.04." >&2
  exit 1
fi

echo "== 2/6 Memory"
total_mb=$(free -m | awk '/^Mem:/{print $2}')
if [ "$total_mb" -lt 1500 ] && ! swapon --show | grep -q .; then
  echo "Small server (${total_mb} MB): adding 2 GB of swap so nothing runs out of memory"
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

echo "== 3/6 CampusBot code"
if [ -d "$APP/.git" ]; then
  git -C "$APP" pull --ff-only
else
  git clone --depth 1 "$REPO" "$APP"
fi

echo "== 4/6 Python packages"
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

echo "== 5/6 Settings (.env)"
if [ ! -f "$APP/.env" ]; then
  cat > "$APP/.env" <<'ENV'
# Copy these from Render -> your campusbot service -> Environment. Don't add WEBHOOK_URL here.
TELEGRAM_BOT_TOKEN=
ADMIN_IDS=
DATABASE_URL=
COLLEGE_NAME=
GEMINI_API_KEY=
GROQ_API_KEY=
RATE_PER_MIN=30
TZ_OFFSET_MINUTES=330
ENV
  chmod 600 "$APP/.env"
  echo
  echo "Now fill in your settings:   nano $APP/.env"
  echo "(paste the values from Render, save with Ctrl+O Enter, exit with Ctrl+X), then run this script again."
  exit 0
fi
chmod 600 "$APP/.env"
if grep -qE '^(WEBHOOK_URL|RENDER_EXTERNAL_URL)=.+' "$APP/.env"; then
  echo "Remove the WEBHOOK_URL line from $APP/.env (this server uses polling), then run again." >&2
  exit 1
fi
if ! grep -qE '^TELEGRAM_BOT_TOKEN=.+:.+' "$APP/.env" || ! grep -qE '^DATABASE_URL=postgres' "$APP/.env"; then
  echo "TELEGRAM_BOT_TOKEN or DATABASE_URL is still empty in $APP/.env. Fill them in and run again." >&2
  exit 1
fi

echo "== 6/6 Background service (starts by itself after every reboot)"
sudo tee /etc/systemd/system/campusbot.service >/dev/null <<UNIT
[Unit]
Description=CampusBot (Telegram)
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$APP
ExecStart=$APP/.venv/bin/python -m campusbot
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable campusbot >/dev/null
sudo systemctl restart campusbot
sleep 12
if systemctl is-active --quiet campusbot; then
  echo
  journalctl -u campusbot -n 5 --no-pager -o cat || true
  echo
  echo "CampusBot is running. Send /start to your bot on Telegram."
  echo "Logs: journalctl -u campusbot -f      Restart: sudo systemctl restart campusbot"
else
  echo "CampusBot did not start. Details:" >&2
  journalctl -u campusbot -n 30 --no-pager -o cat >&2 || true
  exit 1
fi
