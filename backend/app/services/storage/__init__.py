from sqlalchemy.orm import Session

from app.core.settings_store import get_setting
from app.services.storage.base import PhotoStorage, StorageUnavailable


def get_storage(db: Session, mode: str | None = None) -> PhotoStorage:
    """The mode is chosen explicitly by the Developer. We never fall back to another backend silently:
    if Drive is selected and unreachable, work queues until it returns."""
    mode = mode or get_setting(db, "storage_mode")
    if mode == "drive":
        from app.services.storage.gdrive import GoogleDriveStorage
        return GoogleDriveStorage(db)
    if mode in ("local", "local_test"):
        from app.services.storage.local import LocalFolderStorage
        return LocalFolderStorage()
    raise StorageUnavailable(f"Unknown storage mode: {mode}")
