from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.permissions import require_permission
from app.core.security import hash_token, new_token
from app.db.models import AuditLog, AuthSession, Photo, PhotographerProfile, Role, User, Wedding
from app.db.session import get_db, utcnow

router = APIRouter(prefix="/admin", tags=["admin"])


class PhotographerIn(BaseModel):
    email: EmailStr
    display_name: str
    phone: str | None = None


class PhotographerPatch(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=120)
    phone: str | None = Field(None, max_length=30)


def _photographers(db):
    return db.query(User).join(Role).filter(Role.name == "photographer")


@router.get("/overview")
def overview(user=Depends(require_permission("dashboard.admin")), db: Session = Depends(get_db)):
    ph = _photographers(db)
    return {
        "photographers_total": ph.count(),
        "photographers_active": ph.filter(User.status == "active").count(),
        "weddings_total": db.query(func.count(Wedding.id)).scalar(),
        "weddings_active": db.query(func.count(Wedding.id)).filter(Wedding.status == "active").scalar(),
        "photos_total": db.query(func.count(Photo.id)).scalar(),
        "guest_searches": 0,  # populated from Milestone 4
        "storage_bytes": db.query(func.coalesce(func.sum(Photo.size_bytes), 0)).scalar(),
    }


@router.get("/photographers")
def list_photographers(user=Depends(require_permission("photographer.manage")), db: Session = Depends(get_db)):
    return [{"id": u.id, "email": u.email, "display_name": u.profile.display_name if u.profile else "",
             "status": u.status, "last_login": u.last_login} for u in _photographers(db).order_by(User.created_at)]


@router.post("/photographers", status_code=201)
def create_photographer(body: PhotographerIn, request: Request,
                        actor=Depends(require_permission("photographer.manage")), db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.query(User).filter_by(email=email).first():
        raise HTTPException(409, "An account with this email already exists.")
    role = db.query(Role).filter_by(name="photographer").one()
    token = new_token()
    u = User(email=email, role_id=role.id, status="invited", invite_token_hash=hash_token(token),
             invite_expires_at=utcnow() + timedelta(days=3))
    db.add(u)
    db.flush()
    db.add(PhotographerProfile(user_id=u.id, display_name=body.display_name, phone=body.phone))
    db.commit()
    audit(db, "photographer.created", actor.id, "user", u.id, request=request)
    # The invite link is shown once. Email delivery is not configured yet; share it securely.
    return {"id": u.id, "invite_path": f"/invite/{token}", "expires_in_days": 3}


def _set_status(db, user_id, status, actor, request, action):
    u = db.get(User, user_id)
    if not u or u.role.name != "photographer":
        raise HTTPException(404, "Photographer not found.")
    u.status = status
    if status != "active":
        db.query(AuthSession).filter_by(user_id=u.id).delete()
    db.commit()
    audit(db, action, actor.id, "user", u.id, request=request)
    return {"ok": True}


@router.post("/photographers/{user_id}/deactivate")
def deactivate(user_id: str, request: Request, actor=Depends(require_permission("photographer.manage")),
               db: Session = Depends(get_db)):
    return _set_status(db, user_id, "disabled", actor, request, "photographer.deactivated")


@router.post("/photographers/{user_id}/activate")
def activate(user_id: str, request: Request, actor=Depends(require_permission("photographer.manage")),
             db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target and (target.status == "invited" or not target.password_hash):
        raise HTTPException(409, "This photographer has not set a password yet. Share their invitation link.")
    return _set_status(db, user_id, "active", actor, request, "photographer.activated")


@router.get("/weddings")
def weddings(user=Depends(require_permission("wedding.view.all")), db: Session = Depends(get_db)):
    return [{"id": w.id, "name": w.name, "status": w.status, "wedding_date": w.wedding_date}
            for w in db.query(Wedding).order_by(Wedding.created_at.desc()).limit(200)]


@router.get("/audit-logs")
def audit_logs(user=Depends(require_permission("audit.view")), db: Session = Depends(get_db)):
    rows = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(100).all()
    return [{"id": r.id, "action": r.action, "actor_id": r.actor_id, "target_type": r.target_type,
             "created_at": r.created_at} for r in rows]


@router.patch("/photographers/{user_id}")
def edit_photographer(user_id: str, body: PhotographerPatch, request: Request,
                      actor=Depends(require_permission("photographer.manage")), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if not u or u.role.name != "photographer" or not u.profile:
        raise HTTPException(404, "Photographer not found.")
    changes = body.model_dump(exclude_unset=True)
    if changes.get("display_name") is None and "display_name" in changes:
        raise HTTPException(422, "Name cannot be empty.")
    for k, v in changes.items():
        setattr(u.profile, k, v)
    db.commit()
    audit(db, "photographer.edited", actor.id, "user", u.id, reason=",".join(sorted(changes)), request=request)
    return {"ok": True}
