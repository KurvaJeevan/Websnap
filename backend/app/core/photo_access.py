"""Who may touch photo bytes. Owners always; staff only with an active, audited grant."""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.permissions import user_permissions
from app.db.models import SupportAccessGrant, User, Wedding, WeddingPhotographer
from app.db.session import utcnow


def active_grant(db: Session, user_id: str, wedding_id: str):
    return (db.query(SupportAccessGrant)
            .filter(SupportAccessGrant.wedding_id == wedding_id, SupportAccessGrant.grantee_id == user_id,
                    SupportAccessGrant.revoked_at.is_(None), SupportAccessGrant.expires_at > utcnow())
            .order_by(SupportAccessGrant.expires_at.desc()).first())


def photo_level(db: Session, user: User, wedding_id: str) -> str | None:
    if db.get(WeddingPhotographer, (wedding_id, user.id)) and user.role.name == "photographer":
        return "owner"
    return "grant" if active_grant(db, user.id, wedding_id) else None


def require_photo_access(db: Session, user: User, wedding_id: str, action: str = "view"):
    w = db.get(Wedding, wedding_id)
    level = photo_level(db, user, wedding_id) if w else None
    if not level:
        raise HTTPException(404, "Wedding not found.")  # same answer as "does not exist"
    perms = user_permissions(db, user)
    ok = {"view": True,
          "upload": ("photo.upload" if level == "owner" else "photo.upload.support") in perms,
          "delete": ("photo.delete.own" if level == "owner" else "photo.delete.support") in perms}[action]
    if not ok:
        raise HTTPException(403, "You do not have permission to do this.")
    return w, level
