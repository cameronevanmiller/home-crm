"""Copies data/home.db to backups/home-YYYY-MM-DD.db and keeps the newest KEEP.

Uses SQLite's online backup API, so it's safe while the app is running.
Run by the com.homecrm.backup launchd job nightly (see install_backup.sh),
or by hand:  .venv/bin/python deploy/backup.py

To restore: stop the app, copy a backup over data/home.db, start the app:
  launchctl unload ~/Library/LaunchAgents/com.homecrm.server.plist
  cp backups/home-2026-12-12.db data/home.db
  launchctl load -w ~/Library/LaunchAgents/com.homecrm.server.plist
"""
import sqlite3
import sys
from datetime import date
from pathlib import Path

KEEP = 14  # days of backups to keep

REPO = Path(__file__).resolve().parent.parent
DB = REPO / "data" / "home.db"
BACKUPS = REPO / "backups"


def main():
    if not DB.exists():
        print(f"No database at {DB} -- nothing to back up")
        return 0
    BACKUPS.mkdir(exist_ok=True)
    target = BACKUPS / f"home-{date.today().isoformat()}.db"
    tmp = target.with_suffix(".db.tmp")

    src = sqlite3.connect(DB)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    check = sqlite3.connect(tmp)
    try:
        ok = check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        check.close()
    if not ok:
        tmp.unlink(missing_ok=True)
        print("Backup failed integrity check -- previous backups left untouched")
        return 1
    tmp.replace(target)

    old = sorted(BACKUPS.glob("home-*.db"))[:-KEEP]
    for f in old:
        f.unlink()
    print(f"Backed up to {target} ({target.stat().st_size} bytes); removed {len(old)} old backup(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
