"""TEST-MODE storage on local disk. Never a cloud alternative; selected explicitly by the Developer."""
import re
import shutil
from pathlib import Path

from app.core.config import settings
from app.services.storage.base import PhotoStorage, StorageError

_SAFE = re.compile(r"^[A-Za-z0-9._-]+$")


class LocalFolderStorage(PhotoStorage):
    name = "local"

    def __init__(self):
        self.base = Path(settings.local_storage_dir).resolve()

    def _dir(self, wedding, sub: str) -> Path:
        d = self.base / wedding.folder_name / sub
        d.mkdir(parents=True, exist_ok=True)
        return d

    def ensure_wedding_folders(self, wedding) -> dict:
        for sub in ("Originals", "Thumbnails", "EventAssets"):
            self._dir(wedding, sub)
        return {}

    def upload_original(self, wedding, src_path, stored_name):
        if not _SAFE.match(stored_name):
            raise StorageError("Unsafe file name.")
        dest = self._dir(wedding, "Originals") / stored_name
        shutil.copyfile(src_path, dest)
        return dest.relative_to(self.base).as_posix()

    def upload_thumbnail(self, wedding, data, stored_name):
        if not _SAFE.match(stored_name):
            raise StorageError("Unsafe file name.")
        dest = self._dir(wedding, "Thumbnails") / stored_name
        dest.write_bytes(data)
        return dest.relative_to(self.base).as_posix()

    def upload_preview(self, wedding, data, stored_name):
        if not _SAFE.match(stored_name):
            raise StorageError("Unsafe file name.")
        stem = Path(stored_name).stem
        dest = self._dir(wedding, "Thumbnails") / f"{stem}_preview.jpg"
        dest.write_bytes(data)
        return dest.relative_to(self.base).as_posix()

    def _resolve(self, ref: str) -> Path:
        p = (self.base / ref).resolve()
        if self.base not in p.parents:  # path traversal guard
            raise StorageError("Invalid storage reference.")
        return p

    def read_original(self, ref):
        p = self._resolve(ref)
        if not p.exists():
            raise StorageError("Original file not found in local storage.")
        return p.read_bytes()

    def delete(self, ref):
        self._resolve(ref).unlink(missing_ok=True)
