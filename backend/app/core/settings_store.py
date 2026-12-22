from sqlalchemy.orm import Session

from app.core.crypto import decrypt, encrypt
from app.db.models import SystemSetting

DEFAULTS = {"default_retention_days": "90", "max_upload_mb": "25", "announcement": "",
            "event_storage_limit_gb": "20", "storage_mode": "local_test"}


def get_setting(db: Session, key: str, default: str | None = None) -> str | None:
    row = db.get(SystemSetting, key)
    if row is None or row.value is None:
        return DEFAULTS.get(key, default)
    return decrypt("settings", row.value.encode()).decode() if row.is_secret else row.value


def get_int(db: Session, key: str) -> int:
    return int(get_setting(db, key))


def set_setting(db: Session, key: str, value: str | None, secret: bool = False, by: str | None = None):
    row = db.get(SystemSetting, key) or SystemSetting(key=key)
    row.is_secret, row.updated_by = secret, by
    row.value = None if value is None else (encrypt("settings", value.encode()).decode() if secret else value)
    db.add(row)
    db.commit()


def delete_setting(db: Session, key: str):
    row = db.get(SystemSetting, key)
    if row:
        db.delete(row)
        db.commit()
