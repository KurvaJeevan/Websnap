"""Scoped zero-secret remote laptop processor API.

A ProcessorToken grants upload + face-index submission strictly for ONE wedding.
DATABASE_URL, SECRET_KEY, and Google OAuth credentials never leave the VPS:
- `POST /api/processor/init-upload` returns single-file Google Drive resumable upload URLs.
- The laptop resizes thumb/preview, runs YuNet+SFace locally, uploads bytes straight to Drive,
  and sends only the Drive file IDs + normalized face vectors to `POST /api/processor/complete-upload`.
"""
import json
import os
import re
import secrets
from datetime import datetime, timedelta

import numpy as np
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.photo_access import require_photo_access
from app.core.rate_limit import RateLimiter, client_key
from app.core.security import current_user, hash_token
from app.core.settings_store import get_int
from app.db.models import FaceEmbedding, Photo, ProcessorToken, User, Wedding
from app.db.session import get_db, utcnow
from app.services.faces import matcher
from app.services.faces.opencv_service import OpenCVFaceService
from app.services.storage import get_storage
from app.services.storage.base import StorageError, StorageUnavailable
from app.services.storage.gdrive import GoogleDriveStorage

router = APIRouter(tags=["processor"])
processor_limiter = RateLimiter(limit=300, window_s=60)
MAX_FACES_PER_PHOTO = 100


def _safe_name(name: str | None) -> str:
    base = os.path.basename((name or "photo.jpg").replace("\\", "/"))
    return re.sub(r"[^\w.\- ()]", "_", base)[:200] or "photo.jpg"


def _resolve_processor_token(
    request: Request,
    x_processor_token: str | None = Header(default=None, alias="X-Processor-Token"),
    db: Session = Depends(get_db),
) -> tuple[ProcessorToken, Wedding]:
    processor_limiter.check(client_key(request))
    if not x_processor_token or len(x_processor_token) > 128 or not x_processor_token.startswith("wsp_"):
        raise HTTPException(401, "Missing or invalid processor token.")
    tok = db.query(ProcessorToken).filter_by(token_hash=hash_token(x_processor_token)).first()
    now = utcnow()
    if not tok or tok.revoked_at or (tok.expires_at and tok.expires_at < now):
        raise HTTPException(401, "Processor token is expired or revoked.")
    w = db.get(Wedding, tok.wedding_id)
    if not w or w.status in ("closed", "suspended", "inactive"):
        raise HTTPException(403, "This wedding is not accepting uploads.")
    if not tok.last_used_at or (now - tok.last_used_at).total_seconds() >= 60:
        tok.last_used_at = now
        db.commit()
    return tok, w


# ---- Management endpoints (photographer owner or admin) ------------------------------------
class TokenCreateIn(BaseModel):
    label: str = Field(default="Laptop processor", min_length=1, max_length=80)
    expires_hours: int = Field(default=48, ge=1, le=720)


@router.post("/weddings/{wedding_id}/processor-tokens", status_code=201)
def create_processor_token(
    wedding_id: str,
    body: TokenCreateIn,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    w, _ = require_photo_access(db, user, wedding_id, "upload")
    raw = f"wsp_{secrets.token_urlsafe(32)}"
    tok = ProcessorToken(
        wedding_id=w.id,
        token_hash=hash_token(raw),
        label=body.label.strip(),
        created_by=user.id,
        expires_at=utcnow() + timedelta(hours=body.expires_hours),
    )
    db.add(tok)
    audit(db, "processor_token.created", user.id, "wedding", w.id, reason=tok.label, ip=client_key(request))
    db.commit()
    return {
        "id": tok.id,
        "wedding_id": tok.wedding_id,
        "wedding_name": w.name,
        "label": tok.label,
        "expires_at": tok.expires_at.isoformat() if tok.expires_at else None,
        "token": raw,  # shown ONCE
    }


@router.get("/weddings/{wedding_id}/processor-tokens")
def list_processor_tokens(
    wedding_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_photo_access(db, user, wedding_id, "upload")
    rows = (
        db.query(ProcessorToken)
        .filter_by(wedding_id=wedding_id)
        .order_by(ProcessorToken.created_at.desc())
        .all()
    )
    return {
        "tokens": [
            {
                "id": t.id,
                "label": t.label,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "expires_at": t.expires_at.isoformat() if t.expires_at else None,
                "revoked_at": t.revoked_at.isoformat() if t.revoked_at else None,
                "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
            }
            for t in rows
        ]
    }


@router.delete("/weddings/{wedding_id}/processor-tokens/{token_id}")
def revoke_processor_token(
    wedding_id: str,
    token_id: str,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_photo_access(db, user, wedding_id, "upload")
    tok = db.query(ProcessorToken).filter_by(id=token_id, wedding_id=wedding_id).first()
    if not tok:
        raise HTTPException(404, "Processor token not found.")
    if not tok.revoked_at:
        tok.revoked_at = utcnow()
        audit(db, "processor_token.revoked", user.id, "wedding", wedding_id, reason=tok.label, ip=client_key(request))
        db.commit()
    return {"ok": True}


# ---- Remote processor endpoints (X-Processor-Token only; zero secrets on laptop) -----------
@router.get("/processor/wedding")
def processor_wedding(
    auth: tuple[ProcessorToken, Wedding] = Depends(_resolve_processor_token),
):
    tok, w = auth
    return {
        "wedding_id": w.id,
        "wedding_name": w.name,
        "token_label": tok.label,
        "expires_at": tok.expires_at.isoformat() if tok.expires_at else None,
        "model_version": OpenCVFaceService.version,
    }


class InitUploadIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(gt=0)
    mime_type: str = Field(default="image/jpeg", max_length=80)
    width: int = Field(gt=0, le=30000)
    height: int = Field(gt=0, le=30000)
    taken_at: str | None = None
    thumb_size_bytes: int = Field(gt=0, le=10 * 1024 * 1024)
    preview_size_bytes: int = Field(gt=0, le=20 * 1024 * 1024)


@router.post("/processor/init-upload")
def init_upload(
    body: InitUploadIn,
    auth: tuple[ProcessorToken, Wedding] = Depends(_resolve_processor_token),
    db: Session = Depends(get_db),
):
    tok, w = auth
    max_mb = get_int(db, "max_upload_mb", 100)
    if body.size_bytes > max_mb * 1024 * 1024:
        raise HTTPException(413, f"File exceeds the {max_mb} MB limit.")

    dup = db.query(Photo).filter_by(wedding_id=w.id, content_hash=body.content_hash).first()
    if dup and dup.guest_status == "ready":
        return {"status": "duplicate", "photo_id": dup.id}

    try:
        storage = get_storage(db)
    except (StorageUnavailable, StorageError) as e:
        raise HTTPException(503, str(e))
    if not isinstance(storage, GoogleDriveStorage):
        raise HTTPException(503, "Direct processor uploads require Google Drive storage mode.")

    try:
        updates = storage.ensure_wedding_folders(w)
        if updates:
            for k, v in updates.items():
                setattr(w, k, v)
            db.commit()
    except (StorageUnavailable, StorageError) as e:
        raise HTTPException(503, str(e))

    safe_name = _safe_name(body.filename)
    taken_dt = None
    if body.taken_at:
        try:
            taken_dt = datetime.fromisoformat(body.taken_at.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            taken_dt = None

    if dup:
        photo = dup
    else:
        photo = Photo(
            wedding_id=w.id,
            content_hash=body.content_hash,
            filename=safe_name,
            size_bytes=body.size_bytes,
            width=body.width,
            height=body.height,
            taken_at=taken_dt,
            storage_backend="drive",
            status="pending",
            upload_status="uploading",
            processing_status="pending",
            guest_status="waiting",
            uploaded_by=tok.created_by,
        )
        db.add(photo)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.query(Photo).filter_by(wedding_id=w.id, content_hash=body.content_hash).first()
            return {"status": "duplicate", "photo_id": existing.id if existing else None}

    stem = os.path.splitext(safe_name)[0][:120]
    stored_orig = f"{photo.id}_{safe_name}"
    stored_thumb = f"{photo.id}_{stem}_thumb.jpg"
    stored_preview = f"{photo.id}_{stem}_preview.jpg"

    try:
        orig_url = storage.create_resumable_upload_url(
            w.drive_originals_folder_id,
            stored_orig,
            body.mime_type,
            body.size_bytes,
            app_properties={"wedsnap_name": stored_orig},
        )
        thumb_url = storage.create_resumable_upload_url(
            w.drive_thumbnails_folder_id,
            stored_thumb,
            "image/jpeg",
            body.thumb_size_bytes,
        )
        preview_url = storage.create_resumable_upload_url(
            w.drive_thumbnails_folder_id,
            stored_preview,
            "image/jpeg",
            body.preview_size_bytes,
        )
    except (StorageUnavailable, StorageError) as e:
        raise HTTPException(503, str(e))

    return {
        "status": "ready_to_upload",
        "photo_id": photo.id,
        "upload_urls": {
            "original": orig_url,
            "thumb": thumb_url,
            "preview": preview_url,
        },
    }


class FaceIn(BaseModel):
    bbox: list[float] = Field(min_length=4, max_length=4)
    quality: float = Field(ge=0.0, le=1.0)
    embedding: list[float] = Field(min_length=64, max_length=1024)


class CompleteUploadIn(BaseModel):
    photo_id: str = Field(min_length=1, max_length=64)
    drive_file_id: str = Field(min_length=1, max_length=128)
    thumbnail_file_id: str = Field(min_length=1, max_length=128)
    preview_file_id: str = Field(min_length=1, max_length=128)
    model_version: str = Field(default=OpenCVFaceService.version, max_length=60)
    faces: list[FaceIn] = Field(default_factory=list, max_length=MAX_FACES_PER_PHOTO)


@router.post("/processor/complete-upload")
def complete_upload(
    body: CompleteUploadIn,
    auth: tuple[ProcessorToken, Wedding] = Depends(_resolve_processor_token),
    db: Session = Depends(get_db),
):
    _, w = auth
    photo = db.query(Photo).filter_by(id=body.photo_id, wedding_id=w.id).first()
    if not photo:
        raise HTTPException(404, "Photo not found in this wedding.")

    # Replace any prior embeddings for idempotency if retried.
    db.query(FaceEmbedding).filter_by(photo_id=photo.id, wedding_id=w.id).delete()

    saved_faces = 0
    for f in body.faces[:MAX_FACES_PER_PHOTO]:
        vec = np.asarray(f.embedding, dtype=np.float32)
        if not np.all(np.isfinite(vec)):
            continue
        norm = float(np.linalg.norm(vec))
        if norm == 0.0:
            continue
        vec = vec / norm
        db.add(FaceEmbedding(
            photo_id=photo.id,
            wedding_id=w.id,
            bbox=json.dumps([round(float(x), 5) for x in f.bbox]),
            quality=float(f.quality),
            embedding=matcher.encode_embedding(vec),
            model_version=body.model_version,
        ))
        saved_faces += 1

    photo.storage_backend = "drive"
    photo.drive_file_id = body.drive_file_id
    photo.thumbnail_file_id = body.thumbnail_file_id
    photo.preview_file_id = body.preview_file_id
    photo.upload_status = "uploaded"
    photo.processing_status = "completed"
    photo.guest_status = "ready"
    photo.status = "processed"
    db.commit()

    matcher.forget(w.id)
    return {"status": "ready", "photo_id": photo.id, "faces_indexed": saved_faces}
