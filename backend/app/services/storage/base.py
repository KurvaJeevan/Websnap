from abc import ABC, abstractmethod


class StorageUnavailable(Exception):
    """Temporary: network down, Drive busy/quota, or needs reconnect. Work stays queued, nothing is lost."""


class StorageAuthError(StorageUnavailable):
    """Drive credentials were rejected: the Developer must reconnect."""


class StorageError(Exception):
    """Permanent failure for this item."""


class PhotoStorage(ABC):
    name: str

    @abstractmethod
    def ensure_wedding_folders(self, wedding) -> dict:
        """Return Wedding column updates (Drive folder ids). Empty dict if nothing to record."""

    @abstractmethod
    def upload_original(self, wedding, src_path: str, stored_name: str) -> str:
        """Store the original; return an opaque reference (Drive file id / relative path)."""

    @abstractmethod
    def upload_thumbnail(self, wedding, data: bytes, stored_name: str) -> str | None: ...

    def upload_preview(self, wedding, data: bytes, stored_name: str) -> str | None:
        return None

    @abstractmethod
    def read_original(self, ref: str) -> bytes: ...

    @abstractmethod
    def delete(self, ref: str) -> None: ...

    def quota(self) -> dict | None:
        return None
