from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.weddings import ANY_MANAGE, _load
from app.core.audit import audit
from app.db.models import GuestEvent, GuestRequest, GuestSearchSession, Photo
from app.db.session import get_db, utcnow
from app.workers.worker import purge_wedding_biometrics

router = APIRouter(prefix="/weddings/{wedding_id}", tags=["event-ops"])


@router.get("/stats")
def stats(wedding_id: str, user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    """Aggregate counters only. One guest's selfie or search is never visible."""
    w = _load(db, user, wedding_id)
    ev = dict(db.query(GuestEvent.kind, func.count(GuestEvent.id)).filter_by(wedding_id=w.id).group_by(GuestEvent.kind).all())
    return {"gallery_views": ev.get("view", 0), "searches": db.query(func.count(GuestSearchSession.id)).filter_by(wedding_id=w.id).scalar(),
            "downloads": ev.get("download", 0), "photos": dict(db.query(Photo.status, func.count(Photo.id)).filter_by(wedding_id=w.id).group_by(Photo.status).all())}


@router.post("/biometrics/purge")
def purge(wedding_id: str, request: Request, user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    w = _load(db, user, wedding_id)
    purge_wedding_biometrics(db, w, user.id, "manual purge")
    audit(db, "wedding.biometrics_purge_requested", user.id, "wedding", w.id, request=request)
    return {"ok": True, "purged_at": w.biometrics_purged_at}


@router.get("/guest-requests")
def guest_requests(wedding_id: str, user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    w = _load(db, user, wedding_id)
    rows = db.query(GuestRequest).filter_by(wedding_id=w.id).order_by(GuestRequest.created_at.desc()).limit(100).all()
    return [{"id": r.id, "message": r.message, "contact": r.contact, "status": r.status, "created_at": r.created_at} for r in rows]


@router.post("/guest-requests/{request_id}/resolve")
def resolve(wedding_id: str, request_id: str, request: Request, user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    w = _load(db, user, wedding_id)
    r = db.get(GuestRequest, request_id)
    if not r or r.wedding_id != w.id:
        raise HTTPException(404, "Request not found.")
    r.status, r.resolved_at = "resolved", utcnow()
    db.commit()
    audit(db, "guest_request.resolved", user.id, "wedding", w.id, request=request)
    return {"ok": True}
