"""Background worker: uploads originals, builds thumbnails, extracts face templates.
Run separately:  python -m app.workers.worker
Design rules: nothing is ever lost (Drive/model outages just re-queue), every job is idempotent,
and failures back off exponentially before being marked failed for a human to retry."""
import json
import logging
import shutil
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
UPLOAD_WORKERS = 4  # concurrent Drive uploads so weak networks don't stall the queue
FACE_WORKERS = 2    # decode/resize runs in parallel; OpenCV inference is lock-guarded
IDLE_SLEEP_S = 0.5
_claim_lock = threading.Lock()
_folder_lock = threading.Lock()


class Permanent(Exception):
    """Do not retry (e.g. the staged file is gone)."""


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(15 * 2 ** attempts, 1800))


def _claim(db: Session, model):
    with _claim_lock:
        now = utcnow()
        job = (db.query(model).filter(model.state == "queued")
               .filter(or_(model.next_retry_at.is_(None), model.next_retry_at <= now))
               .order_by(model.created_at).first())
        if job:
            job.state = "running"
            db.commit()
        return job


def _fail_or_retry(db, job, photo, err: Exception):
    job.attempts += 1
    job.last_error = str(err)[:500]
    if isinstance(err, Permanent) or job.attempts >= settings.max_attempts:
        job.state = "failed"
        if photo:
            photo.status = "failed"
        log.error("Job %s failed permanently: %s", job.id, err)
    else:
        job.state, job.next_retry_at = "queued", utcnow() + _backoff(job.attempts)
        log.warning("Job %s will retry in %s: %s", job.id, _backoff(job.attempts), err)
    db.commit()


def _wait(db, job, err: Exception, delay=WAIT_UNAVAILABLE):
    """Service unavailable: keep the job queued without using up attempts."""
    job.state, job.next_retry_at, job.last_error = "queued", utcnow() + delay, str(err)[:500]
    db.commit()
    log.info("Waiting (%s): %s", job.id, err)


def stored_name(photo: Photo) -> str:
    staged = images.staging_path(photo.wedding_id, photo.id)

    if staged.exists():
        extension = images.get_extension(staged)
    else:
        extension = Path(photo.filename).suffix.lower()

    return f"{photo.id}{extension}"


# ---- upload ---------------------------------------------------------------------------------
def do_upload(db: Session, job: UploadJob):
    photo = db.get(Photo, job.photo_id)
    if photo is None:
        job.state = "done"
        return
    wedding = db.get(Wedding, photo.wedding_id)
    staged = images.staging_path(photo.wedding_id, photo.id)
    already = photo.drive_file_id or photo.local_path
    thumb = None
    if not already:
        if not staged.exists():
            raise Permanent("The staged file is missing. Please upload this photo again.")
        thumb = images.write_derivatives(photo.wedding_id, photo.id, staged)  # 1. thumbnails first
        storage = get_storage(db)                                             # may raise StorageUnavailable
        with _folder_lock:
            # Refresh so concurrent upload threads reuse folders created by the first thread.
            db.refresh(wedding)
            updates = storage.ensure_wedding_folders(wedding)
            if updates:
                for k, v in updates.items():
                    setattr(wedding, k, v)
                db.commit()
        ref = storage.upload_original(wedding, str(staged), stored_name(photo))  # 2. original
        photo.storage_backend = storage.name
        if storage.name == "drive":
            photo.drive_file_id = ref
        else:
            photo.local_path = ref
        try:                                                                  # 3. thumbnail mirror (best effort)
            storage.upload_thumbnail(wedding, thumb, stored_name(photo))
        except (StorageUnavailable, StorageError) as e:
            log.warning("Thumbnail mirror skipped for %s: %s", photo.id, e)
    photo.status = "uploaded"
    job.state, job.last_error = "done", None
    if not db.query(ProcessingJob).filter_by(photo_id=photo.id, type="faces").first():
        db.add(ProcessingJob(photo_id=photo.id, type="faces", state="queued"))
    db.commit()


# ---- face processing ---------------------------------------------------------------------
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


def do_faces(db: Session, job: ProcessingJob):
    photo = db.get(Photo, job.photo_id)
    if photo is None:
        job.state = "done"
        return
    wedding = db.get(Wedding, photo.wedding_id)
    if wedding.biometrics_purged_at:
        job.state, job.last_error = "skipped", "Face data was purged for this event."
        db.commit()
        return
    svc = get_face_service()
    ok, msg = svc.available()
    if not ok:
        raise FaceUnavailable(msg)
    path, is_temp = _local_copy(db, photo)
    try:
        faces = svc.process_image(path)
    finally:
        if is_temp:
            path.unlink(missing_ok=True)
    db.query(FaceEmbedding).filter_by(photo_id=photo.id).delete()
    now = utcnow()
    for f in faces:
        db.add(FaceEmbedding(photo_id=photo.id, wedding_id=photo.wedding_id, bbox=json.dumps([round(x, 4) for x in f.bbox]),
                             quality=f.score, embedding=matcher.encode_embedding(f.embedding),
                             model_version=svc.version, created_at=now))
    photo.faces_count, photo.status, photo.processed_at = len(faces), "processed", now
    job.state, job.last_error = "done", None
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
        db.query(model).filter_by(state="running").update({"state": "queued"})
    db.commit()


def _stage_loop(name: str, model, runner, stop):
    while not stop():
        busy = False
        try:
            with SessionLocal() as db:
                job = _claim(db, model)
                if job:
                    busy = True
                    runner(db, job)
        except Exception:  # noqa: BLE001
            log.exception("Worker %s loop error", name)
            busy = False
        if not busy:
            time.sleep(IDLE_SLEEP_S)


def worker_loop(stop=lambda: False):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with SessionLocal() as db:
        reset_stale(db)
    threads = [
        threading.Thread(
            target=_stage_loop,
            args=(f"upload-{i + 1}", UploadJob, _run_upload_job, stop),
            daemon=True,
            name=f"wedsnap-upload-{i + 1}",
        )
        for i in range(UPLOAD_WORKERS)
    ]
    # Run face detection in dedicated threads so finished uploads become searchable immediately
    # instead of waiting for every remaining Drive upload to complete.
    threads.extend(
        threading.Thread(
            target=_stage_loop,
            args=(f"faces-{i + 1}", ProcessingJob, _run_face_job, stop),
            daemon=True,
            name=f"wedsnap-faces-{i + 1}",
        )
        for i in range(FACE_WORKERS)
    )
    for t in threads:
        t.start()
    last_hb = last_clean = 0.0
    log.info("Worker started (%d upload threads + %d face threads)", UPLOAD_WORKERS, FACE_WORKERS)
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
