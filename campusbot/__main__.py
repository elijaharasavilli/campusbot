"""Start CampusBot:  python -m campusbot"""

from __future__ import annotations

import logging
import sys

from . import __version__, config
from .hub import Hub
from .store import Store


def main() -> int:
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    s = config.load()
    problems = []
    if not s.token or ":" not in s.token:
        problems.append("TELEGRAM_BOT_TOKEN is missing. Get it from @BotFather and put it in .env")
    if not s.owner_ids:
        problems.append("ADMIN_IDS is missing. Get your numeric ID from @userinfobot and put it in .env")
    if problems:
        print("CampusBot can't start yet:\n  - " + "\n  - ".join(problems), file=sys.stderr)
        print("See START-HERE.md for the 5-minute setup.", file=sys.stderr)
        return 1
    if s.webhook_url and s.database_url.startswith("sqlite"):
        logging.warning("Cloud mode with a SQLite file: data is lost on every redeploy. Set DATABASE_URL (Neon).")
    store = Store(s.database_url)
    brain = Hub(s, store)  # v4: one bot, many colleges (each college sees only its own files and people)
    where = "Postgres" if s.database_url.startswith("postgresql") else "SQLite file campusbot.db"
    logging.info("CampusBot %s · %d college(s) · database: %s · owner: %s", __version__, len(brain.colleges()),
                 where, ", ".join(map(str, sorted(s.owner_ids))))
    from .telegram_app import run_polling, run_webhook

    if s.whatsapp.enabled and not s.webhook_url:
        logging.warning("WhatsApp settings found, but WhatsApp only works in cloud mode (Render, WEBHOOK_URL set). "
                        "On your laptop only Telegram runs.")
    if s.webhook_url:
        run_webhook(brain)
    else:
        run_polling(brain)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
