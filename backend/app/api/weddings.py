from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.config import settings
from app.core.permissions import require_any, user_permissions
from app.core.qr import guest_url, png_bytes, token_for
from app.core.security import hash_token
from app.core.settings_store import get_int
from app.db.models import (Photo, PhotographerProfile, QRAccessToken, User, Wedding,
                           WeddingPhotographer)
from app.db.session import get_db, new_id, utcnow
from app.services import images

router = APIRouter(prefix="/weddings", tags=["weddings"])
ANY_MANAGE = require_any("wedding.manage.own", "wedding.manage.all")


class WeddingIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    bride: str | None = Field(None, max_length=120)
    groom: str | None = Field(None, max_length=120)
    wedding_date: date | None = None
    venue: str | None = Field(None, max_length=200)
    welcome_message: str | None = Field(None, max_length=500)
    photographer_id: str | None = None  # required when an admin creates the wedding


class WeddingPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    bride: str | None = Field(None, max_length=120)
    groom: str | None = Field(None, max_length=120)
    wedding_date: date | None = None
    venue: str | None = Field(None, max_length=200)
    welcome_message: str | None = Field(None, max_length=500)
    guest_access_enabled: bool | None = None
    allow_original_download: bool | None = None
    allow_guest_browse_all: bool | None = None
    show_studio_logo: bool | None = None
    expires_on: date | None = None
    retention_days: int | None = Field(None, ge=1, le=3650)
    status: Literal["active", "inactive", "closed"] | None = None
    match_threshold: float | None = Field(None, ge=0.2, le=0.8)


def _end_of_day(d: date | None):
    return datetime.combine(d, time(23, 59, 59)) if d else None


def active_qr(db: Session, wedding_id: str, kind: str = "selfie") -> QRAccessToken | None:
    now = utcnow()
    return (db.query(QRAccessToken)
            .filter(QRAccessToken.wedding_id == wedding_id, QRAccessToken.kind == kind,
                    QRAccessToken.revoked_at.is_(None))
            .filter((QRAccessToken.expires_at.is_(None)) | (QRAccessToken.expires_at > now))
            .order_by(QRAccessToken.created_at.desc()).first())


def _new_qr(db: Session, wedding_id: str, kind: str = "selfie") -> QRAccessToken:
    qr_id = new_id()
    qr = QRAccessToken(id=qr_id, wedding_id=wedding_id, kind=kind, token_hash=hash_token(token_for(qr_id)))
    db.add(qr)
    return qr


def _load(db: Session, user: User, wedding_id: str) -> Wedding:
    """Ownership scoping. Unknown and not-yours both return 404 so ids can't be probed."""
    perms = user_permissions(db, user)
    w = db.get(Wedding, wedding_id)
    if w and ("wedding.manage.all" in perms or
              ("wedding.manage.own" in perms and db.get(WeddingPhotographer, (w.id, user.id)))):
        return w
    raise HTTPException(404, "Wedding not found.")


def _owner(db: Session, wedding_id: str):
    row = (db.query(PhotographerProfile.user_id, PhotographerProfile.display_name,
                    PhotographerProfile.studio_name, PhotographerProfile.logo_asset_id)
           .join(WeddingPhotographer, WeddingPhotographer.user_id == PhotographerProfile.user_id)
           .filter(WeddingPhotographer.wedding_id == wedding_id).first())
    if not row:
        return None
    return {"id": row[0], "name": row[1], "studio_name": row[2], "has_logo": bool(row[3])}


def _safe_asset(folder: str, filename: str | None) -> Path | None:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    root = Path(folder).resolve()
    p = (root / filename).resolve()
    if p.parent != root or not p.is_file():
        return None
    return p


def _out(db: Session, w: Wedding, with_owner=False) -> dict:
    d = {c: getattr(w, c) for c in ("id", "name", "folder_name", "bride", "groom", "wedding_date", "venue",
                                    "welcome_message", "status", "guest_access_enabled",
                                    "allow_original_download", "allow_guest_browse_all", "show_studio_logo",
                                    "expires_at", "retention_days", "created_at", "match_threshold",
                                    "biometrics_purged_at")}
    d["cover_url"] = f"/api/weddings/{w.id}/cover?v={w.cover_asset_id}" if w.cover_asset_id else None
    d["photo_count"] = db.query(func.count(Photo.id)).filter_by(wedding_id=w.id).scalar()
    d["qr_active"] = active_qr(db, w.id, "selfie") is not None
    d["gallery_qr_active"] = active_qr(db, w.id, "gallery") is not None
    if with_owner:
        d["photographer"] = _owner(db, w.id)
    return d


@router.post("", status_code=201)
def create(body: WeddingIn, request: Request, user=Depends(require_any("wedding.create")),
           db: Session = Depends(get_db)):
    if user.role.name == "admin":
        owner = db.get(User, body.photographer_id) if body.photographer_id else None
        if not owner or owner.role.name != "photographer" or owner.status == "disabled":
            raise HTTPException(422, "Choose an active photographer for this wedding.")
    else:
        owner = user
    for attempt in range(2):  # retry once if two weddings race for the same number
        n = (db.query(func.max(Wedding.sequence_no)).scalar() or 0) + 1
        data = body.model_dump(exclude={"photographer_id", "wedding_date"})
        retention = get_int(db, "default_retention_days")
        w = Wedding(sequence_no=n, folder_name=f"Wedding_{n:03d}", wedding_date=_end_of_day(body.wedding_date),
                    retention_days=retention, **data)
        if body.wedding_date:  # default expiry = wedding date + platform retention
            w.expires_at = _end_of_day(body.wedding_date + timedelta(days=retention))
        db.add(w)
        try:
            db.flush()
            break
        except IntegrityError:
            db.rollback()
            if attempt:
                raise HTTPException(409, "Could not allocate a wedding number. Please retry.")
    db.add(WeddingPhotographer(wedding_id=w.id, user_id=owner.id, role="owner"))
    _new_qr(db, w.id, "selfie")
    _new_qr(db, w.id, "gallery")
    db.commit()
    audit(db, "wedding.created", user.id, "wedding", w.id, request=request)
    return _out(db, w, with_owner=True)


@router.get("")
def list_weddings(q: str | None = None, photographer_id: str | None = None,
                  user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    perms = user_permissions(db, user)
    query = db.query(Wedding)
    if "wedding.manage.all" not in perms:
        query = query.join(WeddingPhotographer).filter(WeddingPhotographer.user_id == user.id)
    elif photographer_id:
        query = query.join(WeddingPhotographer).filter(WeddingPhotographer.user_id == photographer_id)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(Wedding.name.ilike(like) | Wedding.bride.ilike(like) | Wedding.groom.ilike(like))
    return [_out(db, w, with_owner=True) for w in query.order_by(Wedding.created_at.desc()).limit(200)]


@router.get("/{wedding_id}")
def get_one(wedding_id: str, user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    return _out(db, _load(db, user, wedding_id), with_owner=True)


@router.patch("/{wedding_id}")
def update(wedding_id: str, body: WeddingPatch, request: Request, user=Depends(ANY_MANAGE),
           db: Session = Depends(get_db)):
    w = _load(db, user, wedding_id)
    is_admin = "wedding.manage.all" in user_permissions(db, user)
    if w.status == "suspended" and not is_admin:
        raise HTTPException(403, "This wedding was suspended by an administrator.")
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        raise HTTPException(422, "Wedding name cannot be empty.")
    for k, v in changes.items():
        if k == "wedding_date":
            w.wedding_date = _end_of_day(v)
        elif k == "expires_on":
            w.expires_at = _end_of_day(v)
        elif v is None and k in ("guest_access_enabled", "allow_original_download", "allow_guest_browse_all", "show_studio_logo", "retention_days", "status"):
            continue
        else:
            setattr(w, k, v)
    db.commit()
    audit(db, "wedding.updated", user.id, "wedding", w.id, reason=",".join(sorted(changes)), request=request)
    return _out(db, w, with_owner=True)


def _admin_status(wedding_id, status, action, request, user, db):
    w = db.get(Wedding, wedding_id)
    if not w:
        raise HTTPException(404, "Wedding not found.")
    w.status = status
    db.commit()
    audit(db, action, user.id, "wedding", w.id, request=request)
    return _out(db, w, with_owner=True)


@router.post("/{wedding_id}/suspend")
def suspend(wedding_id: str, request: Request, user=Depends(require_any("wedding.manage.all")),
            db: Session = Depends(get_db)):
    return _admin_status(wedding_id, "suspended", "wedding.suspended", request, user, db)


@router.post("/{wedding_id}/unsuspend")
def unsuspend(wedding_id: str, request: Request, user=Depends(require_any("wedding.manage.all")),
              db: Session = Depends(get_db)):
    return _admin_status(wedding_id, "active", "wedding.unsuspended", request, user, db)


# ---- QR codes -------------------------------------------------------------------------------
def _qr_load(db, user, wedding_id):
    if not {"qr.manage.own", "qr.manage.all"} & user_permissions(db, user):
        raise HTTPException(403, "You do not have permission to do this.")
    return _load(db, user, wedding_id)


QRKind = Literal["selfie", "gallery"]


@router.get("/{wedding_id}/qr")
def qr_info(wedding_id: str, kind: QRKind = "selfie", user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    w = _qr_load(db, user, wedding_id)
    qr = active_qr(db, w.id, kind)
    return {"kind": kind, "active": bool(qr), "url": guest_url(token_for(qr.id)) if qr else None}


@router.get("/{wedding_id}/qr.png")
def qr_png(wedding_id: str, kind: QRKind = "selfie", download: bool = False,
           user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    w = _qr_load(db, user, wedding_id)
    qr = active_qr(db, w.id, kind)
    if not qr:
        raise HTTPException(404, "Guest access is revoked. Generate a new QR code.")
    headers = {"Cache-Control": "private, no-store"}
    if download:
        suffix = "Gallery_QR" if kind == "gallery" else "QR"
        headers["Content-Disposition"] = f'attachment; filename="{w.folder_name}_{suffix}.png"'
    return Response(png_bytes(guest_url(token_for(qr.id))), media_type="image/png", headers=headers)


def _revoke_all(db, wedding_id, kind: str = "selfie"):
    now = utcnow()
    for qr in db.query(QRAccessToken).filter_by(wedding_id=wedding_id, kind=kind, revoked_at=None):
        qr.revoked_at = now


@router.post("/{wedding_id}/qr/regenerate")
def qr_regenerate(wedding_id: str, request: Request, kind: QRKind = "selfie",
                  user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    w = _qr_load(db, user, wedding_id)
    _revoke_all(db, w.id, kind)
    _new_qr(db, w.id, kind)
    db.commit()
    audit(db, "qr.regenerated", user.id, "wedding", w.id, reason=kind, request=request)
    return qr_info(wedding_id, kind, user, db)


@router.post("/{wedding_id}/qr/revoke")
def qr_revoke(wedding_id: str, request: Request, kind: QRKind = "selfie",
              user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    w = _qr_load(db, user, wedding_id)
    _revoke_all(db, w.id, kind)
    db.commit()
    audit(db, "qr.revoked", user.id, "wedding", w.id, reason=kind, request=request)
    return {"kind": kind, "active": False, "url": None}


# ---- Cover image ----------------------------------------------------------------------------
@router.post("/{wedding_id}/cover")
def upload_cover(wedding_id: str, request: Request, file: UploadFile = File(...), user=Depends(ANY_MANAGE),
                 db: Session = Depends(get_db)):
    w = _load(db, user, wedding_id)
    is_admin = "wedding.manage.all" in user_permissions(db, user)
    if w.status == "suspended" and not is_admin:
        raise HTTPException(403, "This wedding was suspended by an administrator.")
    max_bytes = get_int(db, "max_upload_mb") * (1 << 20)
    folder = Path(settings.covers_dir)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".incoming-{new_id()}"
    size = 0
    try:
        with open(tmp, "wb") as out:
            while chunk := file.file.read(1 << 20):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(422, f"Cover image must be smaller than {max_bytes // (1 << 20)} MB.")
                out.write(chunk)
        if size == 0:
            raise HTTPException(422, "File is empty.")
        try:
            images.inspect_image(tmp)
        except ValueError as e:
            raise HTTPException(422, str(e))
        # Render to a fast, universally supported 1920px JPEG for mobile guest pages.
        data = images.render_jpeg(tmp, 1920, quality=86)
        filename = f"{w.id}-{new_id()[:8]}.jpg"
        (folder / filename).write_bytes(data)
        old = _safe_asset(settings.covers_dir, w.cover_asset_id)
        if old:
            old.unlink(missing_ok=True)
        w.cover_asset_id = filename
        db.commit()
        audit(db, "wedding.cover_updated", user.id, "wedding", w.id, request=request)
        return _out(db, w, with_owner=True)
    finally:
        tmp.unlink(missing_ok=True)


@router.get("/{wedding_id}/cover")
def get_cover(wedding_id: str, user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    w = _load(db, user, wedding_id)
    path = _safe_asset(settings.covers_dir, w.cover_asset_id)
    if not path:
        raise HTTPException(404, "No cover image set.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.delete("/{wedding_id}/cover")
def delete_cover(wedding_id: str, request: Request, user=Depends(ANY_MANAGE), db: Session = Depends(get_db)):
    w = _load(db, user, wedding_id)
    is_admin = "wedding.manage.all" in user_permissions(db, user)
    if w.status == "suspended" and not is_admin:
        raise HTTPException(403, "This wedding was suspended by an administrator.")
    old = _safe_asset(settings.covers_dir, w.cover_asset_id)
    if old:
        old.unlink(missing_ok=True)
    w.cover_asset_id = None
    db.commit()
    audit(db, "wedding.cover_removed", user.id, "wedding", w.id, request=request)
    return _out(db, w, with_owner=True)
