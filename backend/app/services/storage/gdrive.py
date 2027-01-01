"""Google Drive storage (the official store for originals). OAuth scope: drive.file only, so the
app can see just the files and folders it created. Tokens are encrypted in the database."""
import io
import json
import logging
import mimetypes
import os
import socket
import threading

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.settings_store import delete_setting, get_setting, set_setting
from app.services.storage.base import (PhotoStorage, StorageAuthError, StorageError, StorageUnavailable)

log = logging.getLogger("wedsnap.drive")
SCOPES = ["https://www.googleapis.com/auth/drive.file"]
FOLDER = "application/vnd.google-apps.folder"
TRANSIENT = {429, 500, 502, 503, 504}
RESUMABLE_THRESHOLD_BYTES = 5 * 1024 * 1024  # single-request upload for typical photos, resumable for >5 MB

_cred_lock = threading.Lock()
_cred_cache: dict[tuple[str, str], object] = {}
_thread_local = threading.local()


def _map_error(e: Exception) -> Exception:
    """Translate Google/network errors into our three categories."""
    from google.auth.exceptions import RefreshError, TransportError
    from googleapiclient.errors import HttpError
    if isinstance(e, RefreshError):
        log.warning("Google Drive token refresh failed: %s", e)
        return StorageAuthError("Google Drive needs to be reconnected (credentials were rejected).")
    if isinstance(e, HttpError):
        status = e.resp.status
        text = (e.content or b"").decode("utf-8", "ignore")
        if status == 401:
            return StorageAuthError("Google Drive needs to be reconnected.")
        if status in TRANSIENT or (status == 403 and ("rateLimit" in text or "RateLimit" in text)):
            return StorageUnavailable(f"Google Drive is busy or rate limited (HTTP {status}).")
        if status == 403 and "storageQuotaExceeded" in text:
            return StorageUnavailable("Google Drive storage is full. Free up space or upgrade the plan.")
        if status == 404:
            return StorageError("Not found in Google Drive.")
        return StorageError(f"Google Drive error {status}.")
    if isinstance(e, (TransportError, OSError, socket.timeout, TimeoutError)):
        return StorageUnavailable("Cannot reach Google Drive (network problem).")
    return e


class GoogleDriveStorage(PhotoStorage):
    name = "drive"

    def __init__(self, db: Session):
        self.db = db
        try:
            raw = get_setting(db, "drive_token")
        except Exception as e:  # noqa: BLE001  (e.g. InvalidToken if SECRET_KEY changed)
            log.warning("Could not decrypt drive_token (%s); reconnect required.", type(e).__name__)
            set_setting(db, "drive_needs_reconnect", "1")
            raise StorageAuthError(
                "Saved Google Drive token could not be decrypted (SECRET_KEY changed?). "
                "Please reconnect Google Drive."
            ) from e
        if not raw:
            raise StorageUnavailable("Google Drive is not connected.")
        if get_setting(db, "drive_needs_reconnect") == "1":
            raise StorageAuthError("Google Drive needs to be reconnected.")
        if not (settings.google_client_id and settings.google_client_secret):
            raise StorageUnavailable(
                "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are missing in this process. "
                "Restart it from backend/ after updating .env."
            )
        self._info = json.loads(raw)
        self._service = None

    def _cache_key(self) -> tuple[str, str]:
        return (self._info["refresh_token"], settings.google_client_id)

    def _get_credentials(self):
        """Reuse valid OAuth access tokens across uploads instead of refreshing on every photo."""
        from google.auth.transport.requests import Request as GoogleAuthRequest
        from google.oauth2.credentials import Credentials

        key = self._cache_key()
        with _cred_lock:
            creds = _cred_cache.get(key)
            if creds is None:
                creds = Credentials(
                    token=None,
                    refresh_token=self._info["refresh_token"],
                    token_uri="https://oauth2.googleapis.com/token",
                    client_id=settings.google_client_id,
                    client_secret=settings.google_client_secret,
                    scopes=SCOPES,
                )
                _cred_cache[key] = creds
            if not creds.valid:
                creds.refresh(GoogleAuthRequest())
            return creds

    def _svc(self):
        if self._service is None:
            from googleapiclient.discovery import build

            key = self._cache_key()
            # Keep one Drive HTTP client per thread (httplib2 is not thread-safe)
            # so keep-alive connections are reused across consecutive uploads.
            cached = getattr(_thread_local, "drive_client", None)
            if cached and cached[0] == key and cached[2].valid:
                self._service = cached[1]
            else:
                creds = self._get_credentials()
                svc = build("drive", "v3", credentials=creds, cache_discovery=False)
                _thread_local.drive_client = (key, svc, creds)
                self._service = svc
        return self._service

    def _run(self, fn):
        try:
            return fn()
        except (StorageUnavailable, StorageError):
            raise
        except Exception as e:  # noqa: BLE001
            mapped = _map_error(e)
            if isinstance(mapped, StorageAuthError):
                key = self._cache_key()
                with _cred_lock:
                    _cred_cache.pop(key, None)
                if getattr(_thread_local, "drive_client", None):
                    del _thread_local.drive_client
                set_setting(self.db, "drive_needs_reconnect", "1")
            if mapped is e:
                raise
            raise mapped from e

    # -- folders -----------------------------------------------------------------------------
    def _find_or_create(self, name: str, parent: str | None) -> str:
        q = f"name='{name.replace(chr(39), '')}' and mimeType='{FOLDER}' and trashed=false"
        q += f" and '{parent}' in parents" if parent else " and 'root' in parents"
        found = self._svc().files().list(q=q, fields="files(id)", pageSize=1).execute().get("files", [])
        if found:
            return found[0]["id"]
        body = {"name": name, "mimeType": FOLDER, **({"parents": [parent]} if parent else {})}
        return self._svc().files().create(body=body, fields="id").execute()["id"]

    def ensure_wedding_folders(self, wedding) -> dict:
        def go():
            if all([wedding.drive_root_folder_id, wedding.drive_originals_folder_id,
                    wedding.drive_thumbnails_folder_id, wedding.drive_assets_folder_id]):
                return {}
            app_root = self._find_or_create("WedSnap", None)
            root = self._find_or_create(wedding.folder_name, app_root)
            return {"drive_root_folder_id": root,
                    "drive_originals_folder_id": self._find_or_create("Originals", root),
                    "drive_thumbnails_folder_id": self._find_or_create("Thumbnails", root),
                    "drive_assets_folder_id": self._find_or_create("EventAssets", root)}
        return self._run(go)

    # -- files -------------------------------------------------------------------------------
    def upload_original(self, wedding, src_path, stored_name, check_existing: bool = True):
        from googleapiclient.http import MediaFileUpload

        def go():
            # Only check Drive for an existing copy on retries (saves a full API round-trip per new photo).
            if check_existing:
                q = f"appProperties has {{ key='wedsnap_name' and value='{stored_name}' }} and trashed=false"
                hit = self._svc().files().list(q=q, fields="files(id)", pageSize=1).execute().get("files", [])
                if hit:
                    return hit[0]["id"]
            mime_type = mimetypes.guess_type(stored_name)[0] or "application/octet-stream"
            use_resumable = os.path.getsize(src_path) > RESUMABLE_THRESHOLD_BYTES
            media = MediaFileUpload(
                src_path,
                mimetype=mime_type,
                resumable=use_resumable,
                **({"chunksize": 8 * 1024 * 1024} if use_resumable else {}),
            )
            req = self._svc().files().create(
                body={"name": stored_name, "parents": [wedding.drive_originals_folder_id],
                      "appProperties": {"wedsnap_name": stored_name}},
                media_body=media, fields="id")
            if not use_resumable:
                return req.execute()["id"]
            resp = None
            while resp is None:
                _, resp = req.next_chunk(num_retries=3)
            return resp["id"]
        return self._run(go)

    def upload_thumbnail(self, wedding, data, stored_name):
        from googleapiclient.http import MediaIoBaseUpload

        def go():
            media = MediaIoBaseUpload(io.BytesIO(data), mimetype="image/jpeg", resumable=False)
            return self._svc().files().create(
                body={"name": stored_name, "parents": [wedding.drive_thumbnails_folder_id]},
                media_body=media, fields="id").execute()["id"]
        return self._run(go)

    def upload_preview(self, wedding, data, stored_name):
        from googleapiclient.http import MediaIoBaseUpload

        stem = os.path.splitext(stored_name)[0]
        preview_name = f"{stem}_preview.jpg"

        def go():
            media = MediaIoBaseUpload(io.BytesIO(data), mimetype="image/jpeg", resumable=False)
            return self._svc().files().create(
                body={"name": preview_name, "parents": [wedding.drive_thumbnails_folder_id]},
                media_body=media, fields="id").execute()["id"]
        return self._run(go)

    def create_resumable_upload_url(
        self,
        folder_id: str,
        name: str,
        mime_type: str,
        size_bytes: int,
        app_properties: dict[str, str] | None = None,
    ) -> str:
        """Create a single-file Google Drive resumable upload URL without exposing OAuth tokens."""
        from google.auth.transport.requests import AuthorizedSession

        def go():
            creds = self._get_credentials()
            authed = AuthorizedSession(creds)
            metadata: dict = {"name": name, "parents": [folder_id]}
            if app_properties:
                metadata["appProperties"] = app_properties
            headers = {
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Type": mime_type or "application/octet-stream",
                "X-Upload-Content-Length": str(int(size_bytes)),
            }
            resp = authed.post(
                "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id",
                json=metadata,
                headers=headers,
                timeout=20,
            )
            if resp.status_code == 401:
                raise StorageAuthError("Google Drive needs to be reconnected.")
            if resp.status_code in TRANSIENT:
                raise StorageUnavailable(f"Google Drive is busy (HTTP {resp.status_code}).")
            if resp.status_code >= 400:
                raise StorageError(f"Could not start Drive upload (HTTP {resp.status_code}).")
            url = resp.headers.get("Location")
            if not url:
                raise StorageError("Google Drive did not return an upload URL.")
            return url

        return self._run(go)

    def read_original(self, ref):
        from googleapiclient.http import MediaIoBaseDownload

        def go():
            buf = io.BytesIO()
            dl = MediaIoBaseDownload(buf, self._svc().files().get_media(fileId=ref))
            done = False
            while not done:
                _, done = dl.next_chunk(num_retries=3)
            return buf.getvalue()
        return self._run(go)

    def delete(self, ref):
        def go():
            try:
                self._svc().files().delete(fileId=ref).execute()
            except StorageError:
                pass
        try:
            self._run(go)
        except StorageError:
            pass  # already gone

    def quota(self):
        def go():
            about = self._svc().about().get(fields="storageQuota,user(emailAddress)").execute()
            q = about.get("storageQuota", {})
            return {"used": int(q.get("usage", 0)), "limit": int(q["limit"]) if q.get("limit") else None,
                    "email": about.get("user", {}).get("emailAddress")}
        return self._run(go)


def clear_drive_connection(db: Session):
    with _cred_lock:
        _cred_cache.clear()
    if getattr(_thread_local, "drive_client", None):
        del _thread_local.drive_client
    for k in ("drive_token", "drive_account_email", "drive_needs_reconnect", "drive_quota_cache"):
        delete_setting(db, k)
