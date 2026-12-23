import json
import os
import secrets
import time

import requests
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.config import settings
from app.core.permissions import require_permission
from app.core.settings_store import delete_setting, get_setting, set_setting
from app.core.status import disk_free_gb, drive_component, drive_info, face_status, worker_status
from app.db.models import Photo, ProcessingJob, UploadJob, Wedding
from app.db.session import get_db, utcnow
from app.services import backup
from app.services.storage.gdrive import SCOPES, GoogleDriveStorage, clear_drive_connection

router = APIRouter(prefix="/developer", tags=["developer"])
STATE_TTL = 600


@router.get("/overview")
def overview(user=Depends(require_permission("system.monitor")), db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        db_comp = {"name": "Database", "status": "ok", "detail": settings.database_url.split(":")[0]}
    except Exception:  # noqa: BLE001
        db_comp = {"name": "Database", "status": "error", "detail": "Unreachable"}
    mode = get_setting(db, "storage_mode")
    comps = [{"name": "Backend API", "status": "ok", "detail": "Running"}, db_comp, drive_component(db),
             face_status(), worker_status(db),
             {"name": "Storage mode", "status": "ok" if mode == "drive" else "warn",
              "detail": "Google Drive" if mode == "drive" else "TEST MODE: photos stay on this computer"}]
    n = lambda m, s: db.query(func.count(m.id)).filter(m.state == s).scalar()
    now = utcnow()

    def _oldest_age(model):
        ts = db.query(func.min(model.created_at)).filter(model.state.in_(("queued", "running"))).scalar()
        return max(0, int((now - ts).total_seconds())) if ts else 0

    mem_mb = None
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux reports KB, macOS reports bytes.
        mem_mb = round(rss / 1024, 1) if os.name == "posix" else None
    except Exception:
        pass

    return {"components": comps, "drive": drive_info(db, with_quota=True),
            "counts": {"upload_failures": n(UploadJob, "failed"), "processing_failures": n(ProcessingJob, "failed"),
                       "weddings": db.query(func.count(Wedding.id)).scalar()},
            "queue": {"uploads_waiting": n(UploadJob, "queued") + n(UploadJob, "running"),
                      "face_jobs_waiting": n(ProcessingJob, "queued") + n(ProcessingJob, "running"),
                      "oldest_upload_age_s": _oldest_age(UploadJob),
                      "oldest_face_age_s": _oldest_age(ProcessingJob),
                      "upload_workers": settings.upload_workers,
                      "face_workers": settings.face_workers},
            "memory_mb": mem_mb,
            "disk_free_gb": disk_free_gb()}


# ---- Google Drive OAuth ------------------------------------------------------------------------
def _flow(state=None):
    from google_auth_oauthlib.flow import Flow
    if not (settings.google_client_id and settings.google_client_secret):
        raise HTTPException(409, "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in the backend .env first.")
    if settings.google_redirect_uri.startswith("http://localhost"):
        os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")  # local development only
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"
    cfg = {"web": {"client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
                   "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                   "token_uri": "https://oauth2.googleapis.com/token", "redirect_uris": [settings.google_redirect_uri]}}
    return Flow.from_client_config(cfg, scopes=SCOPES, redirect_uri=settings.google_redirect_uri, state=state)


@router.post("/drive/connect")
def drive_connect(request: Request, user=Depends(require_permission("drive.configure")), db: Session = Depends(get_db)):
    flow = _flow()
    url, state = flow.authorization_url(access_type="offline", prompt="consent", include_granted_scopes="false")
    set_setting(db, "drive_oauth_state", f"{state}|{user.id}|{flow.code_verifier or ''}|{int(time.time()) + STATE_TTL}", secret=True)
    audit(db, "drive.connect_started", user.id, request=request)
    return {"auth_url": url}


@router.get("/drive/callback")
def drive_callback(request: Request, code: str = "", state: str = "", error: str = "",
                   user=Depends(require_permission("drive.configure")), db: Session = Depends(get_db)):
    saved = get_setting(db, "drive_oauth_state")
    delete_setting(db, "drive_oauth_state")  # single use
    try:
        s_state, s_user, verifier, exp = (saved or "|||0").split("|")
        valid = bool(saved) and secrets.compare_digest(s_state, state) and s_user == user.id and int(exp) > time.time()
    except ValueError:
        valid = False
    if error or not valid or not code:
        audit(db, "drive.connect_failed", user.id, reason=error or "invalid state", request=request)
        return RedirectResponse("/developer?drive=error")
    try:
        flow = _flow(state=state)
        flow.code_verifier = verifier or None
        flow.fetch_token(code=code)
        refresh = flow.credentials.refresh_token
        if not refresh:
            raise ValueError("Google did not return a refresh token")
        set_setting(db, "drive_token", json.dumps({"refresh_token": refresh}), secret=True, by=user.id)
        delete_setting(db, "drive_needs_reconnect")
        q = GoogleDriveStorage(db).quota()
        set_setting(db, "drive_account_email", q.get("email"))
    except Exception as e:  # noqa: BLE001
        audit(db, "drive.connect_failed", user.id, reason=type(e).__name__, request=request)
        return RedirectResponse("/developer?drive=error")
    audit(db, "drive.connected", user.id, reason=q.get("email"), request=request)
    return RedirectResponse("/developer?drive=connected")


@router.post("/drive/disconnect")
def drive_disconnect(request: Request, user=Depends(require_permission("drive.configure")), db: Session = Depends(get_db)):
    raw = get_setting(db, "drive_token")
    if raw:
        try:
            requests.post("https://oauth2.googleapis.com/revoke", params={"token": json.loads(raw)["refresh_token"]}, timeout=10)
        except requests.RequestException:
            pass  # best effort: the token is deleted locally either way
    clear_drive_connection(db)
    audit(db, "drive.disconnected", user.id, request=request)
    return {"ok": True}


class ModeIn(BaseModel):
    mode: str


@router.post("/storage-mode")
def set_mode(body: ModeIn, request: Request, user=Depends(require_permission("drive.configure")), db: Session = Depends(get_db)):
    if body.mode not in ("drive", "local_test"):
        raise HTTPException(422, "Mode must be 'drive' or 'local_test'.")
    d = drive_info(db)
    if body.mode == "drive" and not (d["connected"] and not d["needs_reconnect"]):
        raise HTTPException(409, "Connect Google Drive before switching to it.")
    set_setting(db, "storage_mode", body.mode, by=user.id)
    audit(db, "storage.mode_changed", user.id, reason=body.mode, request=request)
    return {"mode": body.mode}


# ---- monitoring / maintenance -------------------------------------------------------------------
@router.get("/failures")
def failures(user=Depends(require_permission("system.monitor")), db: Session = Depends(get_db)):
    """Job failures with technical detail only: no filenames, no guest data."""
    out = []
    for kind, model in (("upload", UploadJob), ("faces", ProcessingJob)):
        for j in db.query(model).filter(model.state == "failed").limit(50):
            p = db.get(Photo, j.photo_id)
            w = db.get(Wedding, p.wedding_id) if p else None
            out.append({"kind": kind, "photo_id": j.photo_id, "folder": w.folder_name if w else None,
                        "attempts": j.attempts, "error": j.last_error})
    return out


@router.get("/backups")
def backups(user=Depends(require_permission("backup.manage"))):
    return backup.list_backups()


@router.post("/backups", status_code=201)
def make_backup(request: Request, user=Depends(require_permission("backup.manage")), db: Session = Depends(get_db)):
    try:
        info = backup.create_backup()
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    audit(db, "backup.created", user.id, reason=info["name"], request=request)
    return info


@router.get("/health-check")
def health_check(user=Depends(require_permission("system.monitor")), db: Session = Depends(get_db)):
    checks = []
    add = lambda name, ok, detail, warn=False: checks.append({"name": name, "status": "ok" if ok else ("warn" if warn else "error"), "detail": detail})
    free = disk_free_gb()
    add("Disk space", free >= 5, f"{free} GB free", warn=free >= 1)
    w, f, d = worker_status(db), face_status(), drive_component(db)
    add("Background worker", w["status"] == "ok", w["detail"])
    add("Face models", f["status"] == "ok", f["detail"])
    mode = get_setting(db, "storage_mode")
    add("Storage", mode == "drive" and d["status"] == "ok", d["detail"] if mode == "drive" else "Test mode: not using Google Drive", warn=mode != "drive")
    failed = db.query(func.count(UploadJob.id)).filter_by(state="failed").scalar() + db.query(func.count(ProcessingJob.id)).filter_by(state="failed").scalar()
    add("Failed jobs", failed == 0, f"{failed} failed", warn=True)
    add("Secret key", settings.secret_key != "change-me", "Custom key set" if settings.secret_key != "change-me" else "Still the default. Set SECRET_KEY.")
    add("Secure cookies", settings.cookie_secure, "On" if settings.cookie_secure else "Off (fine on localhost, required in production)", warn=True)
    return checks


@router.get("/config")
def config(user=Depends(require_permission("system.config")), db: Session = Depends(get_db)):
    """Read-only view. Secrets are never returned; change them in the server's .env file."""
    return {"environment": settings.app_env, "database": settings.database_url.split(":")[0], "guest_base_url": settings.guest_base_url,
            "storage_mode": get_setting(db, "storage_mode"), "google_client_configured": bool(settings.google_client_id and settings.google_client_secret),
            "google_redirect_uri": settings.google_redirect_uri, "face_match_threshold": settings.face_match_threshold,
            "face_min_score": settings.face_min_score, "max_attempts": settings.max_attempts,
            "session_idle_minutes": settings.session_idle_minutes, "signed_url_ttl_minutes": settings.signed_url_ttl_minutes,
            "embedded_worker": settings.worker_embedded}
