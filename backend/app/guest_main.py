"""Dedicated lightweight Guest API server (read-only gallery, People collections, downloads).

Run separately from app.main so heavy guest viewing/downloading never competes with
photographer uploads, Google Drive sync, or background face processing:

    uvicorn app.guest_main:app --host 0.0.0.0 --port $PORT

No background worker, no upload endpoints, and no eager ML model loading at startup.
"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import guest
from app.core.config import settings
from app.db import models  # noqa: F401  (register tables)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("wedsnap.guest_server")


@asynccontextmanager
async def lifespan(_):
    Path(settings.cache_dir).mkdir(parents=True, exist_ok=True)
    log.info("WedSnap Guest API started (%s)", settings.app_env)
    yield


app = FastAPI(
    title="WedSnap Guest API",
    lifespan=lifespan,
    docs_url=None if settings.app_env == "production" else "/docs",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Consent-Version"],
)
app.include_router(guest.router, prefix="/api")


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "guest"}
