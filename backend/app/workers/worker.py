"""Background worker: uploads originals, builds thumbnails, extracts face templates.
Run separately:  python -m app.workers.worker
Design rules: nothing is ever lost (Drive/model outages just re-queue), every job is idempotent,
and failures back off exponentially before being marked failed for a human to retry."""
import gc
import json
import logging
import os
import shutil
import socket
import tempfile
import threading
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.config import settings
from app.core.settings_store import set_setting
from app.db.models import FaceEmbedding, Photo, ProcessingJob, UploadJob, Wedding
from app.db.session import SessionLocal, utcnow
from app.services import images
from app.services.faces import matcher
from app.services.faces.base import FaceUnavailable
from app.services.faces.opencv_service import get_face_service
from app.services.storage import get_storage
from app.services.storage.base import StorageError, StorageUnavailable

log = logging.getLogger("wedsnap.worker")
WAIT_UNAVAILABLE = timedelta(seconds=30)
IDLE_SLEEP_S = 0.5
WORKER_ID = f"{socket.gethostname()}-{os.getpid()}"
_claim_lock = threading.Lock()
_folder_lock = threading.Lock()


class Permanent(Exception):
    """Do not retry (e.g. the staged file is gone)."""


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(15 * 2 ** attempts, 1800))


def _claim(db: Session, model):
    """Claim one queued job (or reclaim an expired running lease) atomically.

    Uses PostgreSQL SELECT ... FOR UPDATE SKIP LOCKED when running on Postgres,
    and falls back to an in-process lock on SQLite.
    """
    is_pg = db.bind is not None and db.bind.dialect.name == "postgresql"
    lease = timedelta(seconds=max(settings.job_lease_seconds, 30))

    def _pick():
        now = utcnow()
        q = (
            db.query(model)
            .filter(
                or_(
                    (model.state == "queued") & (or_(model.next_retry_at.is_(None), model.next_retry_at <= now)),
                    (model.state == "running") & model.locked_until.isnot(None) & (model.locked_until < now),
                )
            )
            .order_by(model.priority.desc(), model.created_at)
        )
        if is_pg:
            q = q.with_for_update(skip_locked=True)
        job = q.first()
        if job:
            if job.state == "running":
                log.warning("Reclaiming expired lease on job %s (was held by %s)", job.id, job.worker_id)
            job.state = "running"
            job.worker_id = WORKER_ID
            job.locked_until = now + lease
            db.commit()
        return job

    if is_pg:
        return _pick()
    with _claim_lock:
        return _pick()


def _fail_or_retry(db, job, photo, err: Exception):
    job.attempts += 1
    job.last_error = str(err)[:500]
    job.locked_until = None
    job.worker_id = None
    if isinstance(err, Permanent) or job.attempts >= settings.max_attempts:
        job.state = "failed"
        job.completed_at = utcnow()
        if photo:
            photo.status = "failed"
            if isinstance(job, UploadJob):
                photo.upload_status = "failed"
            else:
                photo.processing_status = "failed"
            photo.guest_status = "waiting"
        log.error("Job %s failed permanently: %s", job.id, err)
    else:
        job.state, job.next_retry_at = "queued", utcnow() + _backoff(job.attempts)
        if photo and isinstance(job, UploadJob) and photo.upload_status == "uploading":
            photo.upload_status = "pending"
        log.warning("Job %s will retry in %s: %s", job.id, _backoff(job.attempts), err)
    db.commit()


def _wait(db, job, err: Exception, delay=WAIT_UNAVAILABLE):
    """Service unavailable: keep the job queued without using up attempts."""
    job.state, job.next_retry_at, job.last_error = "queued", utcnow() + delay, str(err)[:500]
    job.locked_until = None
    job.worker_id = None
    db.commit()
    log.info("Waiting (%s): %s", job.id, err)


def stored_name(photo: Photo) -> str:
    staged = images.staging_path(photo.wedding_id, photo.id)

    if staged.exists():
        extension = images.get_extension(staged)
    else:
        extension = Path(photo.filename).suffix.lower()

    return f"{photo.id}{extension}"


# ---- Queue 1: upload original to storage ----------------------------------------------------
def do_upload(db: Session, job: UploadJob):
    photo = db.get(Photo, job.photo_id)
    if photo is None:
        job.state = "done"
        job.locked_until = None
        job.completed_at = utcnow()
        return
    wedding = db.get(Wedding, photo.wedding_id)
    staged = images.staging_path(photo.wedding_id, photo.id)
    already = photo.drive_file_id or photo.local_path
    if not already:
        if not staged.exists():
            raise Permanent("The staged file is missing. Please upload this photo again.")
        photo.upload_status = "uploading"
        db.commit()
        storage = get_storage(db)                                         # may raise StorageUnavailable
        with _folder_lock:
            db.refresh(wedding)
            updates = storage.ensure_wedding_folders(wedding)
            if updates:
                for k, v in updates.items():
                    setattr(wedding, k, v)
                db.commit()
        name = stored_name(photo)
        # Skip the extra Drive lookup round-trip on first attempt; run it only on retries.
        if storage.name == "drive" and job.attempts == 0:
            try:
                ref = storage.upload_original(wedding, str(staged), name, check_existing=False)
            except TypeError:
                ref = storage.upload_original(wedding, str(staged), name)
        else:
            ref = storage.upload_original(wedding, str(staged), name)
        photo.storage_backend = storage.name
        if storage.name == "drive":
            photo.drive_file_id = ref
        else:
            photo.local_path = ref
    photo.upload_status = "uploaded"
    if photo.status == "pending":
        photo.status = "uploaded"
    job.state, job.last_error, job.locked_until, job.worker_id, job.completed_at = (
        "done", None, None, None, utcnow()
    )
    if not db.query(ProcessingJob).filter_by(photo_id=photo.id, type="faces").first():
        db.add(ProcessingJob(photo_id=photo.id, type="faces", state="queued"))
    db.commit()


# ---- Queue 2: post-storage processing (thumbnails/previews -> faces -> guest ready) ---------
def _local_copy(db: Session, photo: Photo):
    staged = images.staging_path(photo.wedding_id, photo.id)
    if staged.exists():
        return staged, False
    storage = get_storage(db, photo.storage_backend)
    data = storage.read_original(photo.drive_file_id or photo.local_path)
    tmp = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
    tmp.write(data)
    tmp.close()
    return Path(tmp.name), True


def _persist_derivatives(db: Session, photo: Photo, wedding: Wedding, path: Path):
    """Generate thumb+preview in ONE decode pass and persist IDs so the Guest server never resizes."""
    thumb_bytes, preview_bytes = images.write_derivatives_pair(photo.wedding_id, photo.id, path)
    if photo.thumbnail_file_id and photo.preview_file_id:
        return
    try:
        storage = get_storage(db, photo.storage_backend)
        with _folder_lock:
            db.refresh(wedding)
            updates = storage.ensure_wedding_folders(wedding)
            if updates:
                for k, v in updates.items():
                    setattr(wedding, k, v)
                db.commit()
        name = stored_name(photo)
        if not photo.thumbnail_file_id:
            photo.thumbnail_file_id = storage.upload_thumbnail(wedding, thumb_bytes, name)
        if not photo.preview_file_id:
            photo.preview_file_id = storage.upload_preview(wedding, preview_bytes, name)
        db.commit()
    except (StorageUnavailable, StorageError) as e:
        log.warning("Persistent derivative upload skipped for %s: %s", photo.id, e)
    finally:
        del thumb_bytes, preview_bytes


def do_faces(db: Session, job: ProcessingJob):
    photo = db.get(Photo, job.photo_id)
    if photo is None:
        job.state = "done"
        job.locked_until = None
        job.completed_at = utcnow()
        return
    wedding = db.get(Wedding, photo.wedding_id)
    if wedding.biometrics_purged_at:
        job.state, job.last_error, job.locked_until, job.worker_id, job.completed_at = (
            "skipped", "Face data was purged for this event.", None, None, utcnow()
        )
        photo.processing_status = "completed"
        db.commit()
        return
    svc = get_face_service()
    ok, msg = svc.available()
    if not ok:
        raise FaceUnavailable(msg)
    path, is_temp = _local_copy(db, photo)
    try:
        # Step 1: thumbnails & previews (single decode) persisted for the separate Guest server.
        if not images.derivative_path(photo.wedding_id, photo.id, "thumb").exists() or not photo.preview_file_id:
            photo.processing_status = "thumbnail_processing"
            db.commit()
            try:
                _persist_derivatives(db, photo, wedding, path)
            except Exception as e:  # noqa: BLE001
                log.warning("Derivative generation skipped for %s: %s", photo.id, e)
        # Step 2: face detection & encrypted embeddings.
        # Reuse the already-created 1600px preview JPEG when available instead of re-decoding
        # the full 24-40 MP original (cuts peak RAM drastically on 512 MB instances).
        photo.processing_status = "face_processing"
        db.commit()
        preview_path = images.derivative_path(photo.wedding_id, photo.id, "preview")
        detect_src = preview_path if preview_path.exists() else path
        faces = svc.process_image(detect_src)
    finally:
        if is_temp:
            path.unlink(missing_ok=True)
        gc.collect()
    db.query(FaceEmbedding).filter_by(photo_id=photo.id).delete()
    now = utcnow()
    for f in faces:
        db.add(FaceEmbedding(photo_id=photo.id, wedding_id=photo.wedding_id, bbox=json.dumps([round(x, 4) for x in f.bbox]),
                             quality=f.score, embedding=matcher.encode_embedding(f.embedding),
                             model_version=svc.version, created_at=now))
    photo.faces_count = len(faces)
    photo.processed_at = now
    photo.processing_status = "completed"
    photo.guest_status = "ready"
    photo.status = "processed"
    job.state, job.last_error, job.locked_until, job.worker_id, job.completed_at = (
        "done", None, None, None, now
    )
    db.commit()
    images.staging_path(photo.wedding_id, photo.id).unlink(missing_ok=True)  # staging is temporary


# ---- loop --------------------------------------------------------------------------------
def _run_upload_job(db: Session, job: UploadJob):
    photo = db.get(Photo, job.photo_id)
    try:
        do_upload(db, job)
    except StorageUnavailable as e:
        _wait(db, job, e)
    except (Permanent, StorageError) as e:
        _fail_or_retry(db, job, photo, e if isinstance(e, Permanent) else Permanent(str(e)))
    except Exception as e:  # noqa: BLE001
        db.rollback()
        _fail_or_retry(db, db.get(UploadJob, job.id), db.get(Photo, job.photo_id), e)


def _run_face_job(db: Session, job: ProcessingJob):
    photo = db.get(Photo, job.photo_id)
    try:
        do_faces(db, job)
    except (FaceUnavailable, StorageUnavailable) as e:
        _wait(db, job, e, timedelta(seconds=60))
    except Exception as e:  # noqa: BLE001
        db.rollback()
        _fail_or_retry(db, db.get(ProcessingJob, job.id), db.get(Photo, job.photo_id), e)


def run_once(db: Session) -> bool:
    """Process at most one job. Returns True if it did something."""
    job = _claim(db, UploadJob)
    if job:
        _run_upload_job(db, job)
        return True
    job = _claim(db, ProcessingJob)
    if job:
        _run_face_job(db, job)
        return True
    return False


def purge_wedding_biometrics(db: Session, wedding: Wedding, actor_id: str | None, reason: str):
    """Delete every face template for the event and its cached derivatives. Idempotent."""
    db.query(FaceEmbedding).filter_by(wedding_id=wedding.id).delete()
    wedding.biometrics_purged_at = utcnow()
    db.commit()
    matcher.forget(wedding.id)
    shutil.rmtree(Path(settings.cache_dir) / wedding.id, ignore_errors=True)
    audit(db, "wedding.biometrics_purged", actor_id, "wedding", wedding.id, reason=reason)


def cleanup_expired(db: Session) -> int:
    n = 0
    for w in db.query(Wedding).filter(Wedding.expires_at.isnot(None), Wedding.expires_at < utcnow(),
                                      Wedding.biometrics_purged_at.is_(None)).all():
        purge_wedding_biometrics(db, w, None, "event expired")
        n += 1
    return n


def reset_stale(db: Session):
    for model in (UploadJob, ProcessingJob):
        db.query(model).filter_by(state="running").update({"state": "queued", "locked_until": None, "worker_id": None})
    db.commit()


def _stage_loop(name: str, model, runner, stop, fallback_model=None, fallback_runner=None):
    while not stop():
        busy = False
        try:
            with SessionLocal() as db:
                job = _claim(db, model)
                if job:
                    busy = True
                    runner(db, job)
                elif fallback_model is not None and fallback_runner is not None:
                    # Work-stealing: when this thread's primary queue is empty, help clear the other queue.
                    # On the next iteration, primary queue is checked first again.
                    job = _claim(db, fallback_model)
                    if job:
                        busy = True
                        fallback_runner(db, job)
        except Exception:  # noqa: BLE001
            log.exception("Worker %s loop error", name)
            busy = False
        if not busy:
            time.sleep(IDLE_SLEEP_S)


def worker_loop(stop=lambda: False):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with SessionLocal() as db:
        reset_stale(db)
    n_up = max(1, settings.upload_workers)
    n_face = max(1, settings.face_workers)
    threads = [
        threading.Thread(
            target=_stage_loop,
            args=(f"upload-{i + 1}", UploadJob, _run_upload_job, stop, ProcessingJob, _run_face_job),
            daemon=True,
            name=f"wedsnap-upload-{i + 1}",
        )
        for i in range(n_up)
    ]
    threads.extend(
        threading.Thread(
            target=_stage_loop,
            args=(f"faces-{i + 1}", ProcessingJob, _run_face_job, stop, UploadJob, _run_upload_job),
            daemon=True,
            name=f"wedsnap-faces-{i + 1}",
        )
        for i in range(n_face)
    )
    for t in threads:
        t.start()
    last_hb = last_clean = 0.0
    log.info(
        "Worker started (%d upload threads + %d face threads, work-stealing=on, lease=%ds)",
        n_up, n_face, settings.job_lease_seconds,
    )
    while not stop():
        try:
            with SessionLocal() as db:
                now = time.monotonic()
                if now - last_hb > 10:
                    set_setting(db, "worker_heartbeat", utcnow().isoformat())
                    last_hb = now
                if now - last_clean > 600:
                    cleanup_expired(db)
                    last_clean = now
        except Exception:  # noqa: BLE001
            log.exception("Worker heartbeat loop error")
        time.sleep(1)
    for t in threads:
        t.join(timeout=5)


if __name__ == "__main__":
    worker_loop()
