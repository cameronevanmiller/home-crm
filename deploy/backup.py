"""Copies data/home.db to backups/home-YYYY-MM-DD.db and keeps the newest KEEP.

Uses SQLite's online backup API, so it's safe while the app is running.
Run by the com.homecrm.backup launchd job nightly (see install_backup.sh),
or by hand:  .venv/bin/python deploy/backup.py

To restore: stop the app, copy a backup over data/home.db, start the app:
  launchctl unload ~/Library/LaunchAgents/com.homecrm.server.plist
  cp backups/home-2026-12-12.db data/home.db
  launchctl load -w ~/Library/LaunchAgents/com.homecrm.server.plist
"""
import shutil
import sqlite3
import sys
from datetime import date
from pathlib import Path

KEEP = 14  # days of backups to keep on the internal drive
EXTERNAL_KEEP = 90  # days to keep on the external drive (plenty of room there)
# A second copy on another drive, so one drive failing can't take out both the
# app and its backups. Skipped quietly when the drive isn't plugged in.
EXTERNAL_DIR = Path("/Volumes/Samsung_T5/home-crm-backups")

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
    copy_external(target)
    return 0


def copy_external(backup):
    if not EXTERNAL_DIR.parent.is_dir():
        print(f"External drive not mounted ({EXTERNAL_DIR.parent}) -- skipped the second copy")
        return
    try:
        EXTERNAL_DIR.mkdir(exist_ok=True)
        dest = EXTERNAL_DIR / backup.name
        shutil.copy2(backup, dest)
        old = sorted(EXTERNAL_DIR.glob("home-*.db"))[:-EXTERNAL_KEEP]
        for f in old:
            f.unlink()
        print(f"Copied to {dest}; removed {len(old)} old external backup(s)")
    except OSError as e:
        # never fail the main backup because of the external drive
        print(f"Couldn't copy to the external drive: {e}")


if __name__ == "__main__":
    sys.exit(main())
