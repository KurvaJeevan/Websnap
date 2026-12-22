from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.permissions import require_permission
from app.core.settings_store import get_setting
from app.db.models import Photo, UploadJob, Wedding, WeddingPhotographer
from app.db.session import get_db

router = APIRouter(prefix="/photographer", tags=["photographer"])


@router.get("/overview")
def overview(user=Depends(require_permission("dashboard.photographer")), db: Session = Depends(get_db)):
    # Ownership scoping lives in the query: only weddings assigned to this user.
    wedding_ids = db.query(WeddingPhotographer.wedding_id).filter_by(user_id=user.id)
    photos = db.query(Photo).filter(Photo.wedding_id.in_(wedding_ids))
    count = lambda s: photos.filter(Photo.status == s).count()
    return {
        "weddings_total": db.query(Wedding).filter(Wedding.id.in_(wedding_ids)).count(),
        "weddings_active": db.query(Wedding).filter(Wedding.id.in_(wedding_ids), Wedding.status == "active").count(),
        "photos_total": photos.count(),
        "awaiting_processing": count("uploaded"),
        "processed": count("processed"),
        "failed": count("failed"),
        "in_progress": count("pending"),
        "announcement": get_setting(db, "announcement") or None,
    }
