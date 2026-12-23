"""Component health used by the Developer dashboard and health checks."""
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.settings_store import get_setting
from app.db.session import utcnow

_quota_mem: dict = {}


def worker_status(db: Session) -> dict:
    hb = get_setting(db, "worker_heartbeat")
    if not hb:
        return {"name": "Background worker", "status": "error", "detail": "Not running. Start it: python -m app.workers.worker"}
    age = (utcnow() - datetime.fromisoformat(hb)).total_seconds()
    return {"name": "Background worker", "status": "ok" if age < 45 else "error",
            "detail": "Running" if age < 45 else f"No heartbeat for {int(age)}s"}


def face_status() -> dict:
    from app.services.faces.opencv_service import get_face_service
    svc = get_face_service()
    ok, msg = svc.available()
    return {"name": "Face recognition", "status": "ok" if ok else "error",
            "detail": f"Models loaded: {svc.version}" if ok else msg}


def drive_info(db: Session, with_quota: bool = False) -> dict:
    configured = bool(settings.google_client_id and settings.google_client_secret)
    token_error = None
    try:
        connected = bool(get_setting(db, "drive_token"))
    except Exception as e:  # noqa: BLE001  (e.g. InvalidToken if SECRET_KEY changed)
        connected = False
        token_error = (
            "Saved Google Drive token could not be decrypted (SECRET_KEY changed?). "
            "Reconnect Google Drive."
        )
    needs = get_setting(db, "drive_needs_reconnect") == "1" or bool(token_error)
    info = {"configured": configured, "connected": connected, "needs_reconnect": needs,
            "account_email": get_setting(db, "drive_account_email"), "mode": get_setting(db, "storage_mode"),
            "quota": None, "quota_error": token_error}
    if with_quota and connected and not needs:
        now = utcnow()
        cached = _quota_mem.get("q")
        if cached and now - cached[0] < timedelta(minutes=5):
            info["quota"] = cached[1]
        else:
            try:
                from app.services.storage.gdrive import GoogleDriveStorage
                q = GoogleDriveStorage(db).quota()
                _quota_mem["q"] = (now, q)
                info["quota"] = q
            except Exception as e:  # noqa: BLE001
                info["quota_error"] = str(e)
    return info


def drive_component(db: Session) -> dict:
    d = drive_info(db, with_quota=True)
    if not d["configured"]:
        return {"name": "Google Drive", "status": "not_configured", "detail": "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env"}
    if not d["connected"]:
        return {"name": "Google Drive", "status": "not_configured", "detail": "Not connected"}
    if d["needs_reconnect"]:
        return {"name": "Google Drive", "status": "error", "detail": "Needs reconnecting"}
    if d["quota_error"]:
        return {"name": "Google Drive", "status": "error", "detail": d["quota_error"]}
    q = d["quota"]
    detail = d["account_email"] or "Connected"
    if q and q.get("limit"):
        pct = round(100 * q["used"] / q["limit"])
        detail += f" · {pct}% of storage used" + (" (almost full)" if pct >= 80 else "")
    return {"name": "Google Drive", "status": "ok", "detail": detail}


def disk_free_gb() -> float:
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    return round(shutil.disk_usage(settings.data_dir).free / 1e9, 1)
