"""Permission catalogue + the single dependency every protected route uses.

Matches the approved permission matrix. Access to private photos or biometrics is
NOT granted to any role here; it requires an active SupportAccessGrant (Milestone 3+).
"""
from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.security import current_user
from app.db.models import Permission, Role, RolePermission, User
from app.db.session import get_db

ROLE_PERMISSIONS: dict[str, list[str]] = {
    "developer": [
        "dashboard.developer", "system.config", "system.monitor", "drive.configure",
        "backup.manage", "user.view", "user.disable", "logs.view.system",
        "wedding.view.metadata", "policy.technical", "photo.delete.support",
    ],
    "photographer": [
        "dashboard.photographer", "wedding.create", "wedding.manage.own", "photo.upload",
        "photo.delete.own", "qr.manage.own", "logs.view.own",
    ],
    "admin": [
        "dashboard.admin", "photographer.manage", "wedding.create", "wedding.view.all",
        "wedding.manage.all", "qr.manage.all", "logs.view.ops", "audit.view",
        "storage.view", "policy.manage", "photo.upload.support", "photo.delete.support",
        "support.self_grant",
    ],
}


def seed_roles_and_permissions(db: Session):
    perms = {}
    for names in ROLE_PERMISSIONS.values():
        for n in names:
            if n not in perms:
                p = db.query(Permission).filter_by(name=n).first() or Permission(name=n)
                db.add(p)
                perms[n] = p
    db.flush()
    for role_name, names in ROLE_PERMISSIONS.items():
        role = db.query(Role).filter_by(name=role_name).first()
        if not role:
            role = Role(name=role_name)
            db.add(role)
            db.flush()
        have = {rp.permission_id for rp in db.query(RolePermission).filter_by(role_id=role.id)}
        for n in names:
            if perms[n].id not in have:
                db.add(RolePermission(role_id=role.id, permission_id=perms[n].id))
    db.commit()


def user_permissions(db: Session, user: User) -> set[str]:
    rows = (db.query(Permission.name).join(RolePermission, RolePermission.permission_id == Permission.id)
            .filter(RolePermission.role_id == user.role_id).all())
    return {r[0] for r in rows}


def require_permission(perm: str):
    def dep(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
        if perm not in user_permissions(db, user):
            raise HTTPException(403, "You do not have permission to do this.")
        return user
    return dep


def require_any(*perms: str):
    def dep(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
        if not set(perms) & user_permissions(db, user):
            raise HTTPException(403, "You do not have permission to do this.")
        return user
    return dep
