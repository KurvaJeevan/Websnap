import sqlite3
from datetime import datetime
from pathlib import Path

from app.core.config import settings

KEEP = 14


def _db_path() -> str:
    if not settings.database_url.startswith("sqlite:///"):
        raise RuntimeError("Built-in backups support SQLite only. For PostgreSQL use pg_dump.")
    return settings.database_url[len("sqlite:///"):]


def create_backup() -> dict:
    """Online, consistent copy via SQLite's backup API (safe while the app is running)."""
    out = Path(settings.backups_dir)
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"wedsnap-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
    src, dst = sqlite3.connect(_db_path()), sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    for old in sorted(out.glob("wedsnap-*.db"))[:-KEEP]:
        old.unlink(missing_ok=True)
    return {"name": dest.name, "bytes": dest.stat().st_size}


def list_backups() -> list[dict]:
    out = Path(settings.backups_dir)
    if not out.exists():
        return []
    return [{"name": p.name, "bytes": p.stat().st_size, "created": datetime.fromtimestamp(p.stat().st_mtime).isoformat()}
            for p in sorted(out.glob("wedsnap-*.db"), reverse=True)]
