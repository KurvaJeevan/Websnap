"""Restore a database backup. Stop the API and worker first.
Usage: python -m app.scripts.restore_backup data/backups/wedsnap-YYYYMMDD-HHMMSS.db
The SECRET_KEY must be the same one the backup was made with, or Drive tokens and face templates cannot be read."""
import shutil
import sys
from pathlib import Path

from app.services.backup import _db_path


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    src, live = Path(sys.argv[1]), Path(_db_path())
    if not src.exists():
        raise SystemExit(f"Backup not found: {src}")
    if input("This replaces the current database. Type RESTORE to continue: ") != "RESTORE":
        raise SystemExit("Cancelled.")
    if live.exists():
        shutil.copyfile(live, f"{live}.pre-restore")
        print(f"Saved the current database as {live}.pre-restore")
    for suffix in ("-wal", "-shm"):
        Path(f"{live}{suffix}").unlink(missing_ok=True)
    shutil.copyfile(src, live)
    print("Restored. Start the API and worker again.")


if __name__ == "__main__":
    main()
