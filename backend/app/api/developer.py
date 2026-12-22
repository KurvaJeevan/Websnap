from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.permissions import require_permission
from app.db.models import AuditLog, Photo, ProcessingJob, Role, UploadJob, User, Wedding
from app.db.session import get_db

router = APIRouter(prefix="/developer", tags=["developer"])


@router.get("/users")
def users(user=Depends(require_permission("user.view")), db: Session = Depends(get_db)):
    rows = db.query(User).join(Role).filter(Role.name.in_(["admin", "photographer"])).order_by(User.created_at).all()
    return [{"id": u.id, "email": u.email, "role": u.role.name, "status": u.status,
             "last_login": u.last_login, "locked": bool(u.locked_until)} for u in rows]


@router.post("/users/{user_id}/disable")
def disable_user(user_id: str, request: Request, actor=Depends(require_permission("user.disable")),
                 db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target or target.role.name == "developer":
        raise HTTPException(404, "User not found.")
    target.status = "disabled"
    from app.db.models import AuthSession
    db.query(AuthSession).filter_by(user_id=target.id).delete()  # kill live sessions
    db.commit()
    audit(db, "user.disabled", actor.id, "user", target.id, "Developer technical support", request)
    return {"ok": True}


@router.get("/logs")
def logs(user=Depends(require_permission("logs.view.system")), db: Session = Depends(get_db)):
    rows = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(100).all()
    return [{"id": r.id, "action": r.action, "actor_id": r.actor_id, "target_type": r.target_type,
             "ip": r.ip, "created_at": r.created_at} for r in rows]


@router.get("/weddings")
def wedding_metadata(user=Depends(require_permission("wedding.view.metadata")), db: Session = Depends(get_db)):
    """Technical metadata only: no names, venues, guests or photos."""
    return [{"id": w.id, "folder_name": w.folder_name, "status": w.status, "created_at": w.created_at,
             "photo_count": db.query(func.count(Photo.id)).filter_by(wedding_id=w.id).scalar()}
            for w in db.query(Wedding).order_by(Wedding.created_at.desc()).limit(200)]


@router.get("/weddings")
def wedding_metadata(user=Depends(require_permission("wedding.view.metadata")), db: Session = Depends(get_db)):
    """Technical metadata only: no names, venues, guests or photos."""
    return [{"id": w.id, "folder_name": w.folder_name, "status": w.status, "created_at": w.created_at,
             "photo_count": db.query(func.count(Photo.id)).filter_by(wedding_id=w.id).scalar()}
            for w in db.query(Wedding).order_by(Wedding.created_at.desc()).limit(200)]
