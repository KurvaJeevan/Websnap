import logging
import threading
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.exc import OperationalError
from fastapi.middleware.cors import CORSMiddleware

from app.api import (admin, admin_ops, auth, developer, developer_ops, event_ops, guest, photographer, photos,
                     processor, support, weddings)
from app.core.config import settings
from app.core.permissions import seed_roles_and_permissions
from app.db import models  # noqa: F401  (register tables)
from app.db.session import SessionLocal

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("wedsnap")


def init_db():
    """Seed roles/permissions. The schema itself is created by `alembic upgrade head`."""
    try:
        with SessionLocal() as db:
            seed_roles_and_permissions(db)
    except OperationalError as e:
        raise RuntimeError("Database is not migrated. Run: alembic upgrade head") from e


@asynccontextmanager
async def lifespan(_):
    init_db()
    for d in (settings.staging_dir, settings.cache_dir, settings.local_storage_dir, settings.backups_dir):
        Path(d).mkdir(parents=True, exist_ok=True)
    stop = threading.Event()
    if settings.worker_embedded:  # convenient on a laptop; on a server run the worker as its own service
        from app.workers.worker import worker_loop
        threading.Thread(target=worker_loop, kwargs={"stop": stop.is_set}, daemon=True, name="wedsnap-worker").start()
    log.info("WedSnap API started (%s)", settings.app_env)
    yield
    stop.set()


app = FastAPI(title="WedSnap API", lifespan=lifespan,
              docs_url=None if settings.app_env == "production" else "/docs")
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_origin], allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   allow_headers=["Content-Type", "X-CSRF-Token", "X-Consent-Version", "X-Processor-Token"])
for r in (auth.router, developer.router, developer_ops.router, admin.router, admin_ops.router, photographer.router,
          weddings.router, event_ops.router, support.router, photos.router, processor.router, guest.router):
    app.include_router(r, prefix="/api")


@app.get("/api/health")
def health():
    return {"status": "ok"}
