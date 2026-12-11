"""Save or restore the whole database (the bot sends one every night by itself; see /jobs).

    python -m campusbot.backup save backup.json.gz
    python -m campusbot.backup restore campusbot-backup-2026-12-11-0200.json.gz          (into an empty database)
    python -m campusbot.backup restore campusbot-backup-2026-12-11-0200.json.gz --force  (replace everything)

It uses DATABASE_URL from your .env (or the SQLite file campusbot.db), like the bot itself.
"""

from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 2 or args[0] not in ("save", "restore"):
        print(__doc__)
        return 2
    from .config import load
    from .store import Store

    store = Store(load().database_url)
    path = Path(args[1])
    if args[0] == "save":
        path.write_bytes(store.backup())
        print(f"Saved {path} ({path.stat().st_size // 1024 + 1} KB)")
        return 0
    try:
        counts = store.restore(path.read_bytes(), force="--force" in args)
    except (ValueError, OSError) as e:
        print(f"Not restored: {e}")
        return 1
    print("Restored: " + ", ".join(f"{k} {v}" for k, v in counts.items() if v))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
