from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.permissions import user_permissions
from app.core.photo_access import active_grant, photo_level
from app.core.security import current_user
from app.db.models import Role, SupportAccessGrant, User, Wedding, WeddingPhotographer
from app.db.session import get_db, utcnow

router = APIRouter(prefix="/weddings/{wedding_id}", tags=["support-access"])


class GrantIn(BaseModel):
    reason: str = Field(min_length=10, max_length=300)
    hours: int = Field(24, ge=1, le=72)
    grantee_id: str | None = None


def _wedding(db, wedding_id):
    w = db.get(Wedding, wedding_id)
    if not w:
        raise HTTPException(404, "Wedding not found.")
    return w


def _is_owner(db, user, wedding_id):
    return user.role.name == "photographer" and db.get(WeddingPhotographer, (wedding_id, user.id)) is not None


@router.get("/photo-access")
def my_access(wedding_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Tells the UI whether this user may see photos (never hides anything by itself: the photo routes enforce it)."""
    _wedding(db, wedding_id)
    level = photo_level(db, user, wedding_id)
    g = active_grant(db, user.id, wedding_id) if level == "grant" else None
    return {"level": level, "grant_expires_at": g.expires_at if g else None}


@router.post("/support-access", status_code=201)
def grant(wedding_id: str, body: GrantIn, request: Request, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    w = _wedding(db, wedding_id)
    perms = user_permissions(db, user)
    if _is_owner(db, user, wedding_id):
        grantee = db.get(User, body.grantee_id) if body.grantee_id else None
        if not grantee or grantee.role.name not in ("admin", "developer") or grantee.status != "active":
            raise HTTPException(422, "Choose an active administrator or developer.")
    elif "support.self_grant" in perms:
        grantee = user  # admin operational access: reason is mandatory, audited, visible to the photographer
    else:
        raise HTTPException(403, "You do not have permission to do this.")
    g = SupportAccessGrant(wedding_id=w.id, grantee_id=grantee.id, granted_by=user.id, reason=body.reason,
                           expires_at=utcnow() + timedelta(hours=body.hours))
    db.add(g)
    db.commit()
    audit(db, "support_access.granted", user.id, "wedding", w.id,
          reason=f"to {grantee.email} for {body.hours}h: {body.reason}", request=request)
    return {"id": g.id, "expires_at": g.expires_at}


@router.get("/support-access")
def list_grants(wedding_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _wedding(db, wedding_id)
    if not (_is_owner(db, user, wedding_id) or "support.self_grant" in user_permissions(db, user)):
        raise HTTPException(404, "Wedding not found.")
    rows = (db.query(SupportAccessGrant).filter(SupportAccessGrant.wedding_id == wedding_id,
                                                SupportAccessGrant.revoked_at.is_(None),
                                                SupportAccessGrant.expires_at > utcnow()).all())
    out = []
    for g in rows:
        grantee, by = db.get(User, g.grantee_id), db.get(User, g.granted_by)
        out.append({"id": g.id, "grantee_email": grantee.email, "grantee_role": grantee.role.name,
                    "self_granted": g.grantee_id == g.granted_by, "granted_by": by.email, "reason": g.reason,
                    "expires_at": g.expires_at, "mine": g.grantee_id == user.id})
    return out


@router.get("/support-access/candidates")
def candidates(wedding_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not _is_owner(db, user, wedding_id):
        raise HTTPException(404, "Wedding not found.")
    rows = db.query(User).join(Role).filter(Role.name.in_(["admin", "developer"]), User.status == "active").all()
    return [{"id": u.id, "email": u.email, "role": u.role.name} for u in rows]


@router.post("/support-access/{grant_id}/revoke")
def revoke(wedding_id: str, grant_id: str, request: Request, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    g = db.get(SupportAccessGrant, grant_id)
    if not g or g.wedding_id != wedding_id:
        raise HTTPException(404, "Not found.")
    if not (_is_owner(db, user, wedding_id) or g.grantee_id == user.id):
        raise HTTPException(404, "Not found.")
    g.revoked_at = utcnow()
    db.commit()
    audit(db, "support_access.revoked", user.id, "wedding", wedding_id, reason=g.id, request=request)
    return {"ok": True}
