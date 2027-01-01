import hashlib
import io
import logging
import os
import re
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.photo_access import require_photo_access
from app.core.rate_limit import RateLimiter
from app.core.security import current_user
from app.core.settings_store import get_int
from app.db.models import FaceEmbedding, Photo, ProcessingJob, UploadJob, User
from app.db.session import get_db, new_id
from app.services import images
from app.services.storage import get_storage
from app.services.storage.base import StorageError, StorageUnavailable

log = logging.getLogger("wedsnap.photos")
router = APIRouter(prefix="/weddings/{wedding_id}/photos", tags=["photos"])
upload_limiter = RateLimiter(limit=120, window_s=60)
MAX_FILES_PER_REQUEST = 100
# Cap concurrent storage downloads and image resizes so bursts of 60+ uncached thumbnails
# never blow up API memory (decoding 6+ full-res originals at once causes 2+ GB swap thrashing).
_STORAGE_READ_SEM = threading.BoundedSemaphore(4)
_RESIZE_SEM = threading.BoundedSemaphore(1)


def _safe_name(name: str | None) -> str:
    base = os.path.basename((name or "photo.jpg").replace("\\", "/"))
    return re.sub(r"[^\w.\- ()]", "_", base)[:200] or "photo.jpg"


def _reject(name, reason):
    return {"filename": name, "status": "rejected", "reason": reason, "photo_id": None}



def _ingest(db: Session, wedding, user: User, f: UploadFile, max_bytes: int) -> dict:
    name = _safe_name(f.filename)

    folder = Path(images.staging_path(wedding.id, "x").parent)
    folder.mkdir(parents=True, exist_ok=True)

    tmp = folder / f".incoming-{new_id()}"
    h = hashlib.sha256()
    size = 0

    try:
        with open(tmp, "wb") as out:
            while chunk := f.file.read(1 << 20):
                size += len(chunk)

                if size > max_bytes:
                    return _reject(
                        name,
                        f"File is larger than the {max_bytes // (1 << 20)} MB limit."
                    )

                h.update(chunk)
                out.write(chunk)

        if size == 0:
            return _reject(name, "File is empty.")

        try:
            # Header-only validation inside the HTTP request to keep memory low on 512 MB instances.
            w, hgt = images.inspect_image(tmp, decode_pixels=False)
        except ValueError as e:
            return _reject(name, str(e))

        digest = h.hexdigest()

        dup = db.query(Photo.id).filter_by(
            wedding_id=wedding.id,
            content_hash=digest
        ).first()

        if dup:
            return {
                "filename": name,
                "status": "duplicate",
                "reason": "Already uploaded.",
                "photo_id": dup[0]
            }

        taken_at = images.extract_taken_at(tmp)
        photo = Photo(
            wedding_id=wedding.id,
            content_hash=digest,
            filename=name,
            size_bytes=size,
            width=w,
            height=hgt,
            taken_at=taken_at,
            status="pending",
            upload_status="pending",
            processing_status="pending",
            guest_status="waiting",
            uploaded_by=user.id
        )

        db.add(photo)

        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            return {
                "filename": name,
                "status": "duplicate",
                "reason": "Already uploaded.",
                "photo_id": None
            }

        os.replace(tmp, images.staging_path(wedding.id, photo.id))

        db.add(UploadJob(photo_id=photo.id, state="queued"))
        db.commit()

        return {
            "filename": name,
            "status": "queued",
            "reason": None,
            "photo_id": photo.id
        }

    finally:
        tmp.unlink(missing_ok=True)



@router.post("")
def upload(wedding_id: str, request: Request, files: list[UploadFile] = File(...),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    wedding, _ = require_photo_access(db, user, wedding_id, "upload")
    upload_limiter.check(user.id)
    if wedding.status == "suspended":
        raise HTTPException(403, "This wedding is suspended.")
    if wedding.status == "closed":
        raise HTTPException(409, "This event is closed. Reopen it to upload more photos.")
    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(422, f"Please send at most {MAX_FILES_PER_REQUEST} files at a time.")
    max_bytes = get_int(db, "max_upload_mb") * (1 << 20)
    results = [_ingest(db, wedding, user, f, max_bytes) for f in files]
    queued = sum(r["status"] == "queued" for r in results)
    audit(db, "photo.uploaded", user.id, "wedding", wedding.id, reason=f"{queued} queued of {len(results)}", request=request)
    return {"results": results, "queued": queued}


@router.get("")
def list_photos(wedding_id: str, status: str | None = None, limit: int = 60, offset: int = 0,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_photo_access(db, user, wedding_id, "view")
    base = db.query(Photo).filter_by(wedding_id=wedding_id)
    counts = dict(db.query(Photo.status, func.count(Photo.id)).filter_by(wedding_id=wedding_id).group_by(Photo.status).all())
    q = base.filter(Photo.status == status) if status else base
    rows = q.order_by(Photo.created_at.desc()).offset(max(offset, 0)).limit(min(limit, 200)).all()
    ids = [p.id for p in rows]
    errs = {}
    for model in (UploadJob, ProcessingJob):
        for j in db.query(model).filter(model.photo_id.in_(ids), model.last_error.isnot(None)):
            if j.state != "done":
                errs[j.photo_id] = j.last_error
    return {"counts": counts, "total": q.count(),
            "items": [{"id": p.id, "filename": p.filename, "status": p.status,
                       "upload_status": p.upload_status, "processing_status": p.processing_status,
                       "guest_status": p.guest_status, "size_bytes": p.size_bytes,
                       "faces_count": p.faces_count, "created_at": p.created_at, "note": errs.get(p.id)} for p in rows]}


def _photo(db, wedding_id, photo_id) -> Photo:
    p = db.get(Photo, photo_id)
    if not p or p.wedding_id != wedding_id:
        raise HTTPException(404, "Photo not found.")
    return p


def ensure_derivative(db: Session, photo: Photo, kind: str) -> Path:
    path = images.derivative_path(photo.wedding_id, photo.id, kind)
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    deriv_ref = photo.thumbnail_file_id if kind == "thumb" else photo.preview_file_id
    staged = images.staging_path(photo.wedding_id, photo.id)
    ref = photo.drive_file_id or photo.local_path
    storage_backend = photo.storage_backend
    storage = None
    if deriv_ref or (not staged.exists() and ref):
        # Resolve storage client while DB is open, then release the pooled connection
        # before slow Google Drive I/O or image decoding so parallel thumbnails never exhaust QueuePool.
        try:
            storage = get_storage(db, storage_backend)
        except StorageUnavailable as e:
            if not staged.exists():
                raise HTTPException(503, str(e))
        except StorageError as e:
            if not staged.exists():
                raise HTTPException(404, str(e))
    try:
        db.close()
    except Exception:
        pass
    # L2: fetch pre-generated small JPEG directly from storage so the Guest server never resizes originals!
    if deriv_ref and storage is not None:
        try:
            with _STORAGE_READ_SEM:
                data = storage.read_original(deriv_ref)
            path.write_bytes(data)
            return path
        except (StorageUnavailable, StorageError):
            pass  # fall through to staging/original fallback if derivative ref was removed
    if staged.exists():
        with _RESIZE_SEM:
            data = images.render_jpeg(staged, images.EDGES[kind])
    else:
        if not ref or storage is None:
            raise HTTPException(404, "Photo file is not available.")
        try:
            with _STORAGE_READ_SEM:
                raw = storage.read_original(ref)
        except StorageUnavailable as e:
            raise HTTPException(503, str(e))
        except StorageError as e:
            raise HTTPException(404, str(e))
        with _RESIZE_SEM:
            data = images.render_jpeg(io.BytesIO(raw), images.EDGES[kind])
    path.write_bytes(data)
    return path


def read_original_bytes(db: Session, photo: Photo) -> bytes:
    staged = images.staging_path(photo.wedding_id, photo.id)
    ref = photo.drive_file_id or photo.local_path
    if not ref and staged.exists():
        return staged.read_bytes()
    if not ref:
        raise HTTPException(404, "Photo file is not available.")
    try:
        storage = get_storage(db, photo.storage_backend)
    except StorageUnavailable as e:
        raise HTTPException(503, str(e))
    except StorageError as e:
        raise HTTPException(404, str(e))
    try:
        db.close()
    except Exception:
        pass
    try:
        with _STORAGE_READ_SEM:
            return storage.read_original(ref)
    except StorageUnavailable as e:
        raise HTTPException(503, str(e))
    except StorageError as e:
        raise HTTPException(404, str(e))


@router.get("/{photo_id}/{kind}")
def serve(wedding_id: str, photo_id: str, kind: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_photo_access(db, user, wedding_id, "view")
    photo = _photo(db, wedding_id, photo_id)
    safe_filename = photo.filename.replace('"', "")
    headers = {"Cache-Control": "private, max-age=3600"}
    if kind in images.EDGES:
        return FileResponse(ensure_derivative(db, photo, kind), media_type="image/jpeg", headers=headers)
    if kind == "original":
        raw = read_original_bytes(db, photo)

        try:
            mime_type = images.get_mime_type(io.BytesIO(raw))
        except ValueError:
            raise HTTPException(415, "Unsupported original image format.")

        return Response(
            raw,
            media_type=mime_type,
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": f'inline; filename="{safe_filename}"'
            }
        )
    raise HTTPException(404, "Unknown image type.")


@router.delete("/{photo_id}")
def delete(wedding_id: str, photo_id: str, request: Request, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    require_photo_access(db, user, wedding_id, "delete")
    photo = _photo(db, wedding_id, photo_id)
    ref = photo.drive_file_id or photo.local_path
    if ref:
        try:
            st = get_storage(db, photo.storage_backend)
            st.delete(ref)
            for dref in (photo.thumbnail_file_id, photo.preview_file_id):
                if dref:
                    try:
                        st.delete(dref)
                    except (StorageUnavailable, StorageError):
                        pass
        except StorageUnavailable as e:
            raise HTTPException(503, f"Storage is unreachable, so nothing was deleted: {e}")
    db.query(FaceEmbedding).filter_by(photo_id=photo.id).delete()
    db.query(UploadJob).filter_by(photo_id=photo.id).delete()
    db.query(ProcessingJob).filter_by(photo_id=photo.id).delete()
    db.delete(photo)
    db.commit()
    images.staging_path(wedding_id, photo_id).unlink(missing_ok=True)
    for kind in images.EDGES:
        images.derivative_path(wedding_id, photo_id, kind).unlink(missing_ok=True)
    audit(db, "photo.deleted", user.id, "photo", photo_id, request=request)
    return {"ok": True}


@router.post("/{photo_id}/retry")
def retry(wedding_id: str, photo_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_photo_access(db, user, wedding_id, "upload")
    photo = _photo(db, wedding_id, photo_id)
    if photo.status != "failed":
        raise HTTPException(409, "Only failed photos can be retried.")
    stored = bool(photo.drive_file_id or photo.local_path)
    model = ProcessingJob if stored else UploadJob
    job = db.query(model).filter_by(photo_id=photo.id).first()
    if not job:
        job = model(photo_id=photo.id, **({"type": "faces"} if stored else {}))
        db.add(job)
    job.state, job.attempts, job.next_retry_at, job.locked_until, job.worker_id, job.last_error = (
        "queued", 0, None, None, None, None
    )
    if stored:
        photo.status = "uploaded"
        photo.upload_status = "uploaded"
        photo.processing_status = "pending"
    else:
        photo.status = "pending"
        photo.upload_status = "pending"
    photo.guest_status = "waiting"
    db.commit()
    return {"ok": True}
