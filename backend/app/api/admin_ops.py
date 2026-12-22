from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.permissions import require_permission
from app.core.settings_store import get_setting, set_setting
from app.core.status import drive_info
from app.db.models import (Photo, PhotographerProfile, ProcessingJob, SupportAccessGrant, UploadJob, User, Wedding,
                           WeddingPhotographer)
from app.db.session import get_db, utcnow

router = APIRouter(prefix="/admin", tags=["admin"])
LIMITS = {"default_retention_days": (1, 3650), "max_upload_mb": (1, 100), "event_storage_limit_gb": (1, 1000)}
PUBLIC_KEYS = ("default_retention_days", "max_upload_mb", "event_storage_limit_gb", "announcement")


@router.get("/storage")
def storage(user=Depends(require_permission("storage.view")), db: Session = Depends(get_db)):
    limit = int(get_setting(db, "event_storage_limit_gb")) * 10**9
    rows = (db.query(Wedding.id, Wedding.name, Wedding.folder_name, func.count(Photo.id), func.coalesce(func.sum(Photo.size_bytes), 0))
            .outerjoin(Photo, Photo.wedding_id == Wedding.id).group_by(Wedding.id).all())
    events = sorted(({"id": r[0], "name": r[1], "folder": r[2], "photos": r[3], "bytes": int(r[4]),
                      "near_limit": r[4] >= 0.8 * limit} for r in rows), key=lambda e: -e["bytes"])
    d = drive_info(db, with_quota=True)
    pct = round(100 * d["quota"]["used"] / d["quota"]["limit"]) if d["quota"] and d["quota"].get("limit") else None
    since = utcnow() - timedelta(hours=24)
    return {"drive": d, "drive_percent_used": pct, "event_limit_bytes": limit, "events": events[:50],
            "tracked_bytes": sum(e["bytes"] for e in events),
            "upload_activity_24h": db.query(func.count(Photo.id)).filter(Photo.created_at > since).scalar()}


@router.get("/settings")
def get_settings(user=Depends(require_permission("policy.manage")), db: Session = Depends(get_db)):
    return {k: get_setting(db, k) for k in PUBLIC_KEYS}


@router.put("/settings")
def put_settings(body: dict, request: Request, user=Depends(require_permission("policy.manage")), db: Session = Depends(get_db)):
    changed = []
    for k, v in body.items():
        if k not in PUBLIC_KEYS:
            raise HTTPException(422, f"Unknown setting: {k}")
        if k == "announcement":
            if not isinstance(v, str) or len(v) > 300:
                raise HTTPException(422, "Announcement must be text of at most 300 characters.")
            val = v.strip()
        else:
            lo, hi = LIMITS[k]
            if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
                raise HTTPException(422, f"{k} must be a whole number between {lo} and {hi}.")
            val = str(v)
        set_setting(db, k, val, by=user.id)
        changed.append(k)
    audit(db, "settings.updated", user.id, reason=",".join(changed), request=request)
    return {k: get_setting(db, k) for k in PUBLIC_KEYS}


@router.get("/reports")
def reports(user=Depends(require_permission("audit.view")), db: Session = Depends(get_db)):
    fails = []
    for kind, model in (("upload", UploadJob), ("faces", ProcessingJob)):
        for j in db.query(model).filter(model.state == "failed").limit(50):
            p = db.get(Photo, j.photo_id)
            w = db.get(Wedding, p.wedding_id) if p else None
            fails.append({"kind": kind, "wedding": w.name if w else None, "error": j.last_error, "attempts": j.attempts})
    activity = []
    for u in db.query(User).join(PhotographerProfile, PhotographerProfile.user_id == User.id):
        wids = db.query(WeddingPhotographer.wedding_id).filter_by(user_id=u.id)
        activity.append({"name": u.profile.display_name, "email": u.email, "weddings": db.query(Wedding).filter(Wedding.id.in_(wids)).count(),
                         "photos": db.query(func.count(Photo.id)).filter(Photo.wedding_id.in_(wids)).scalar(), "last_login": u.last_login})
    grants = db.query(func.count(SupportAccessGrant.id)).filter(SupportAccessGrant.revoked_at.is_(None), SupportAccessGrant.expires_at > utcnow()).scalar()
    return {"failures": fails, "photographers": activity, "active_support_grants": grants}
