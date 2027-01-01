import io
import logging
import tempfile
import zipfile
from datetime import date, datetime, time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.photos import ensure_derivative, read_original_bytes
from app.core import signing
from app.core.config import settings
from app.core.privacy import CONSENT_VERSION, privacy_notice
from app.core.rate_limit import RateLimiter, client_key
from app.core.security import hash_token
from app.db.models import (GuestEvent, GuestRequest, GuestSearchSession, Photo, PhotographerProfile,
                           QRAccessToken, Wedding, WeddingPhotographer)
from app.db.session import get_db, utcnow
from app.services import images
from app.services.faces import matcher
from app.services.faces.base import FaceUnavailable, MultipleFacesError, NoFaceError
from app.services.faces.opencv_service import get_face_service

log = logging.getLogger("wedsnap.guest")
router = APIRouter(prefix="/guest", tags=["guest"])
ip_limiter = RateLimiter(limit=60, window_s=60)
token_limiter = RateLimiter(limit=300, window_s=60)
search_ip_limiter = RateLimiter(limit=10, window_s=60)
search_token_limiter = RateLimiter(limit=200, window_s=60)
photo_ip_limiter = RateLimiter(limit=900, window_s=60)
photo_token_limiter = RateLimiter(limit=3000, window_s=60)
request_limiter = RateLimiter(limit=5, window_s=3600)
MAX_SELFIE_BYTES = 25 * 1024 * 1024  # allow raw HEIC/MPO/high-res selfies when the browser cannot resize them
ZIP_MAX = 50


def resolve_qr(db: Session, token: str, limiter: RateLimiter = token_limiter) -> tuple[Wedding, QRAccessToken]:
    """Every guest endpoint starts here: token -> (wedding, qr), or an error."""
    if len(token) > 100:
        raise HTTPException(404, "This link is not valid.")
    h = hash_token(token)
    limiter.check(h)
    qr = db.query(QRAccessToken).filter_by(token_hash=h).first()
    now = utcnow()
    if not qr or qr.revoked_at or (qr.expires_at and qr.expires_at < now):
        raise HTTPException(404, "This link is not valid.")
    w = db.get(Wedding, qr.wedding_id)
    if w.status == "closed" or (w.expires_at and w.expires_at < now):
        raise HTTPException(410, "This photo gallery has closed.")
    if w.status in ("suspended", "inactive") or not w.guest_access_enabled:
        raise HTTPException(410, "Photo access for this wedding is paused. Please check back later.")
    return w, qr


def resolve_token(db: Session, token: str, limiter: RateLimiter = token_limiter) -> Wedding:
    return resolve_qr(db, token, limiter)[0]


def _event(db, wedding_id, kind):
    db.add(GuestEvent(wedding_id=wedding_id, kind=kind))
    db.commit()


def _safe_asset(folder: str, filename: str | None) -> Path | None:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    root = Path(folder).resolve()
    p = (root / filename).resolve()
    if p.parent != root or not p.is_file():
        return None
    return p


def _owner_profile(db: Session, wedding_id: str) -> PhotographerProfile | None:
    return (db.query(PhotographerProfile)
            .join(WeddingPhotographer, WeddingPhotographer.user_id == PhotographerProfile.user_id)
            .filter(WeddingPhotographer.wedding_id == wedding_id).first())


@router.get("/{token}")
def landing(token: str, request: Request, db: Session = Depends(get_db)):
    ip_limiter.check(client_key(request))
    w, qr = resolve_qr(db, token)
    _event(db, w.id, "view")
    owner = _owner_profile(db, w.id) if w.show_studio_logo else None
    browse_allowed = qr.kind == "gallery" or bool(w.allow_guest_browse_all)
    eff_ts = func.coalesce(Photo.taken_at, Photo.created_at)
    available_dates: list[str] = []
    time_range = None
    photo_count = None
    if browse_allowed:
        base = db.query(Photo).filter_by(wedding_id=w.id, status="processed")
        photo_count = base.count()
        mn, mx = base.with_entities(func.min(eff_ts), func.max(eff_ts)).one()
        if mn and mx:
            time_range = {"min": mn.isoformat(), "max": mx.isoformat()}
        raw_dates = base.with_entities(func.date(eff_ts)).distinct().order_by(func.date(eff_ts)).all()
        available_dates = [str(r[0]) for r in raw_dates if r[0]]
    return {
        "mode": qr.kind or "selfie",
        "name": w.name,
        "bride": w.bride,
        "groom": w.groom,
        "wedding_date": w.wedding_date,
        "venue": w.venue,
        "welcome_message": w.welcome_message,
        "cover_url": f"/api/guest/{token}/cover?v={w.cover_asset_id}" if w.cover_asset_id else None,
        "studio_name": (owner.studio_name or owner.display_name) if owner else None,
        "studio_logo_url": f"/api/guest/{token}/studio-logo?v={owner.logo_asset_id}" if (owner and owner.logo_asset_id) else None,
        "search_available": w.biometrics_purged_at is None,
        "browse_all_allowed": browse_allowed,
        "original_allowed": bool(w.allow_original_download),
        "photo_count": photo_count,
        "available_dates": available_dates,
        "time_range": time_range,
    }


@router.get("/{token}/cover")
def cover(token: str, request: Request, db: Session = Depends(get_db)):
    ip_limiter.check(client_key(request))
    w = resolve_token(db, token)
    path = _safe_asset(settings.covers_dir, w.cover_asset_id)
    if not path:
        raise HTTPException(404, "No cover image set.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})


@router.get("/{token}/studio-logo")
def studio_logo(token: str, request: Request, db: Session = Depends(get_db)):
    ip_limiter.check(client_key(request))
    w = resolve_token(db, token)
    if not w.show_studio_logo:
        raise HTTPException(404, "Studio logo is hidden for this wedding.")
    owner = _owner_profile(db, w.id)
    path = _safe_asset(settings.logos_dir, owner.logo_asset_id if owner else None)
    if not path:
        raise HTTPException(404, "No studio logo set.")
    media = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(path, media_type=media, headers={"Cache-Control": "public, max-age=3600"})


@router.get("/{token}/privacy")
def privacy(token: str, request: Request, db: Session = Depends(get_db)):
    ip_limiter.check(client_key(request))
    return privacy_notice(resolve_token(db, token))


def _url(token, photo_id, kind, exp, sig):
    return f"/api/guest/{token}/photo/{photo_id}?kind={kind}&exp={exp}&sig={sig}"


def _signed_item(token: str, w_id: str, p: Photo, confidence: str):
    exp, sig = signing.sign(w_id, p.id)
    ts = p.taken_at or p.created_at
    return {
        "photo_id": p.id,
        "exp": exp,
        "sig": sig,
        "confidence": confidence,
        "filename": p.filename,
        "faces_count": p.faces_count or 0,
        "taken_at": ts.isoformat() if ts else None,
        "thumb_url": _url(token, p.id, "thumb", exp, sig),
        "preview_url": _url(token, p.id, "preview", exp, sig),
        "download_url": _url(token, p.id, "download", exp, sig),
    }


def _parse_bound(raw: str | None, date_str: str | None, is_end: bool) -> datetime | None:
    if not raw:
        return None
    s = raw.strip()
    try:
        # HH:MM (optionally combined with date filter)
        if len(s) == 5 and s[2] == ":" and date_str:
            d = date.fromisoformat(date_str)
            hh, mm = int(s[:2]), int(s[3:])
            return datetime.combine(d, time(hh, mm, 59 if is_end else 0))
        return datetime.fromisoformat(s.replace("Z", ""))
    except ValueError:
        return None


def _do_search(db: Session, token: str, ip: str, data: bytes, consent: str | None):
    search_ip_limiter.check(ip)
    w, qr = resolve_qr(db, token, search_token_limiter)
    if consent != CONSENT_VERSION:
        raise HTTPException(400, "Please read and accept the privacy notice first.")
    if w.biometrics_purged_at:
        raise HTTPException(410, "Photo search is no longer available for this wedding.")
    svc = get_face_service()
    ok, msg = svc.available()
    if not ok:
        log.error("Guest search unavailable: %s", msg)
        raise HTTPException(503, "Photo search is not ready yet. Please try again later.")
    try:
        face = svc.embed_selfie(data)          # in memory only; `data` is discarded when this returns
    except NoFaceError:
        raise HTTPException(422, "We couldn't see a face clearly. Try again facing the light, with your whole face in the picture.")
    except MultipleFacesError:
        raise HTTPException(422, "We saw more than one face. Please take a selfie with only you in it.")
    except FaceUnavailable:
        raise HTTPException(503, "Photo search is not ready yet. Please try again later.")
    except Exception as e:  # noqa: BLE001
        log.warning("Selfie could not be read: %s", type(e).__name__)
        raise HTTPException(422, "We couldn't read that image. Please try another selfie.")
    threshold = w.match_threshold or settings.face_match_threshold
    hits = matcher.search(db, w.id, face.embedding, threshold, svc.version)
    ready_map = {
        p.id: p
        for p in db.query(Photo).filter(
            Photo.wedding_id == w.id,
            Photo.status == "processed",
            Photo.id.in_([h[0] for h in hits]),
        ).all()
    } if hits else {}
    results = []
    for pid, score in hits:
        p = ready_map.get(pid)
        if not p:
            continue
        conf = "strong" if score >= threshold + 0.15 else "possible"
        results.append(_signed_item(token, w.id, p, conf))

    db.add(GuestSearchSession(wedding_id=w.id, consent_version=consent, result_count=len(results)))
    db.add(GuestEvent(wedding_id=w.id, kind="search"))
    db.commit()
    return {
        "count": len(results),
        "results": results,
        "original_allowed": bool(w.allow_original_download),
        "browse_all_allowed": qr.kind == "gallery" or bool(w.allow_guest_browse_all),
    }


@router.post("/{token}/search")
async def search(token: str, request: Request, db: Session = Depends(get_db)):
    """Body = the selfie image bytes. Never written to disk or logged; consent travels in a header."""
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > MAX_SELFIE_BYTES:
        raise HTTPException(413, "That image is too large.")
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_SELFIE_BYTES:
            raise HTTPException(413, "That image is too large.")
    if not data:
        raise HTTPException(422, "No image received.")
    return await run_in_threadpool(
        _do_search, db, token, client_key(request), data, request.headers.get("x-consent-version")
    )


def _sort_order(sort: str, eff_ts):
    return {
        "newest": eff_ts.desc(),
        "oldest": eff_ts.asc(),
        "most_faces": Photo.faces_count.desc(),
        "fewest_faces": Photo.faces_count.asc(),
    }.get(sort, eff_ts.desc())


@router.get("/{token}/photos")
def browse_all_photos(
    token: str,
    request: Request,
    offset: int = 0,
    limit: int = 60,
    sort: str = "newest",
    date_filter: str | None = None,
    db: Session = Depends(get_db),
):
    """Full gallery with sorting (newest, oldest, most/fewest people) and optional day filter."""
    photo_ip_limiter.check(client_key(request))
    w, qr = resolve_qr(db, token, photo_token_limiter)
    if qr.kind != "gallery" and not w.allow_guest_browse_all:
        raise HTTPException(403, "Browsing all photos is not enabled for this wedding.")

    eff_ts = func.coalesce(Photo.taken_at, Photo.created_at)
    query = db.query(Photo).filter_by(wedding_id=w.id, status="processed")

    if date_filter and date_filter.strip():
        try:
            d = date.fromisoformat(date_filter.strip())
            query = query.filter(eff_ts >= datetime.combine(d, time.min), eff_ts <= datetime.combine(d, time.max))
        except ValueError:
            raise HTTPException(422, "Invalid date format. Use YYYY-MM-DD.")

    total = query.count()
    rows = query.order_by(_sort_order(sort, eff_ts), Photo.id.asc()).offset(max(offset, 0)).limit(min(max(limit, 1), 120)).all()
    return {
        "total": total,
        "offset": max(offset, 0),
        "original_allowed": bool(w.allow_original_download),
        "items": [_signed_item(token, w.id, p, "gallery") for p in rows],
    }


def _people_threshold(w: Wedding) -> float:
    return max(float(w.match_threshold or settings.face_match_threshold), 0.50)


@router.get("/{token}/people")
def list_people(token: str, request: Request, db: Session = Depends(get_db)):
    """Google Photos-style People collections ordered by photo count (most photos first)."""
    photo_ip_limiter.check(client_key(request))
    w, qr = resolve_qr(db, token, photo_token_limiter)
    if qr.kind != "gallery" and not w.allow_guest_browse_all:
        raise HTTPException(403, "People collections are not enabled for this link.")
    if w.biometrics_purged_at:
        return {"people": []}
    svc = get_face_service()
    clusters = matcher.cluster_people(db, w.id, svc.version, threshold=_people_threshold(w), max_people=50)
    people = []
    for cl in clusters:
        pid = cl["cover_photo_id"]
        exp, sig = signing.sign(w.id, pid)
        avatar = f"/api/guest/{token}/people/{cl['id']}/avatar?p={pid}&e={cl['cover_embedding_id']}&exp={exp}&sig={sig}"
        people.append({"id": cl["id"], "count": cl["count"], "avatar_url": avatar})
    return {"people": people}


@router.get("/{token}/people/{person_id}/avatar")
def person_avatar(
    token: str,
    person_id: str,
    request: Request,
    p: str = "",
    e: str = "",
    exp: int = 0,
    sig: str = "",
    db: Session = Depends(get_db),
):
    """Serve a circular-ready cropped face portrait for a People collection tile."""
    photo_ip_limiter.check(client_key(request))
    w, qr = resolve_qr(db, token, photo_token_limiter)
    if qr.kind != "gallery" and not w.allow_guest_browse_all:
        raise HTTPException(403, "People collections are not enabled for this link.")
    photo = _checked_photo(db, w, p, exp, sig)
    svc = get_face_service()
    clusters = matcher.cluster_people(db, w.id, svc.version, threshold=_people_threshold(w), max_people=50)
    cl = next((c for c in clusters if c["id"] == person_id or c["cover_embedding_id"] == e), None)
    if not cl:
        raise HTTPException(404, "Person not found.")
    bbox = cl["cover_bbox"]
    src_path = ensure_derivative(db, photo, "preview")
    with Image.open(src_path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        iw, ih = im.size
        x, y, bw, bh = bbox
        cx = (x + bw * 0.5) * iw
        cy = (y + bh * 0.48) * ih
        side = max(bw * iw, bh * ih) * 1.9
        left = max(0, int(cx - side * 0.5))
        top = max(0, int(cy - side * 0.5))
        right = min(iw, int(left + side))
        bottom = min(ih, int(top + side))
        crop = im.crop((left, top, max(left + 1, right), max(top + 1, bottom)))
        crop.thumbnail((200, 200), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        crop.save(buf, "JPEG", quality=85, optimize=True)
    return Response(buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/{token}/people/{person_id}/photos")
def person_photos(
    token: str,
    person_id: str,
    request: Request,
    sort: str = "newest",
    offset: int = 0,
    limit: int = 60,
    db: Session = Depends(get_db),
):
    """Return all processed photos for a selected person collection, sorted as requested."""
    photo_ip_limiter.check(client_key(request))
    w, qr = resolve_qr(db, token, photo_token_limiter)
    if qr.kind != "gallery" and not w.allow_guest_browse_all:
        raise HTTPException(403, "People collections are not enabled for this link.")
    if w.biometrics_purged_at:
        raise HTTPException(410, "People collections are no longer available for this wedding.")
    svc = get_face_service()
    clusters = matcher.cluster_people(db, w.id, svc.version, threshold=_people_threshold(w), max_people=50)
    cl = next((c for c in clusters if c["id"] == person_id), None)
    if not cl:
        raise HTTPException(404, "Person not found.")
    eff_ts = func.coalesce(Photo.taken_at, Photo.created_at)
    query = db.query(Photo).filter(
        Photo.wedding_id == w.id,
        Photo.status == "processed",
        Photo.id.in_(cl["photo_ids"]),
    )
    total = query.count()
    rows = query.order_by(_sort_order(sort, eff_ts), Photo.id.asc()).offset(max(offset, 0)).limit(min(max(limit, 1), 120)).all()
    return {
        "person_id": person_id,
        "total": total,
        "offset": max(offset, 0),
        "original_allowed": bool(w.allow_original_download),
        "items": [_signed_item(token, w.id, p, "gallery") for p in rows],
    }


def _checked_photo(db, w: Wedding, photo_id: str, exp: int, sig: str) -> Photo:
    if not signing.verify(w.id, photo_id, exp, sig):
        raise HTTPException(403, "This photo link has expired. Please search again.")
    p = db.get(Photo, photo_id)
    if not p or p.wedding_id != w.id or p.status != "processed":  # never serve another wedding's photo
        raise HTTPException(404, "Photo not found.")
    return p


@router.get("/{token}/photo/{photo_id}")
def photo(token: str, photo_id: str, request: Request, kind: str = "preview", exp: int = 0, sig: str = "",
          db: Session = Depends(get_db)):
    photo_ip_limiter.check(client_key(request))
    w = resolve_token(db, token, photo_token_limiter)
    p = _checked_photo(db, w, photo_id, exp, sig)
    if kind in ("thumb", "preview"):
        return FileResponse(ensure_derivative(db, p, kind), media_type="image/jpeg",
                            headers={"Cache-Control": "private, max-age=600"})
    if kind == "download":
        _event(db, w.id, "download")
        return FileResponse(ensure_derivative(db, p, "preview"), media_type="image/jpeg",
                            headers={"Content-Disposition": f'attachment; filename="{w.name[:40]}_{p.id[:6]}.jpg"'.replace("/", "_")})
    if kind == "original":
        if not w.allow_original_download:
            raise HTTPException(403, "Original-resolution downloads are not enabled for this wedding.")
        _event(db, w.id, "download")
        raw = read_original_bytes(db, p)
        try:
            mime_type = images.get_mime_type(io.BytesIO(raw))
        except ValueError:
            mime_type = "application/octet-stream"
        safe_name = (p.filename or f"{w.name[:40]}_{p.id[:6]}.jpg").replace('"', "").replace("\r", "").replace("\n", "")
        if "." not in safe_name:
            ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp",
                   "image/heic": ".heic", "image/heif": ".heif", "image/avif": ".avif"}.get(mime_type, ".jpg")
            safe_name = f"{safe_name}{ext}"
        return Response(
            raw,
            media_type=mime_type,
            headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
        )
    raise HTTPException(404, "Unknown image type.")


class ZipItem(BaseModel):
    id: str
    exp: int
    sig: str


class ZipIn(BaseModel):
    items: list[ZipItem] = Field(min_length=1, max_length=ZIP_MAX)
    original: bool = False


@router.post("/{token}/zip")
def zip_download(token: str, body: ZipIn, request: Request, db: Session = Depends(get_db)):
    photo_ip_limiter.check(client_key(request))
    w = resolve_token(db, token, photo_token_limiter)
    if body.original and not w.allow_original_download:
        raise HTTPException(403, "Original-resolution downloads are not enabled for this wedding.")
    photos = [_checked_photo(db, w, i.id, i.exp, i.sig) for i in body.items]
    tmp = tempfile.TemporaryFile()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:  # JPEGs are already compressed
        for n, p in enumerate(photos, 1):
            if body.original:
                z.writestr(f"photo_{n:03d}.jpg", read_original_bytes(db, p))
            else:
                z.write(ensure_derivative(db, p, "preview"), f"photo_{n:03d}.jpg")
    tmp.seek(0)
    for _ in photos:
        db.add(GuestEvent(wedding_id=w.id, kind="download"))
    db.commit()

    def stream():
        try:
            while chunk := tmp.read(1 << 20):
                yield chunk
        finally:
            tmp.close()
    return StreamingResponse(stream(), media_type="application/zip",
                             headers={"Content-Disposition": 'attachment; filename="wedding-photos.zip"'})


class DeletionIn(BaseModel):
    message: str = Field(min_length=3, max_length=500)
    contact: str | None = Field(None, max_length=120)


@router.post("/{token}/deletion-request", status_code=201)
def deletion_request(token: str, body: DeletionIn, request: Request, db: Session = Depends(get_db)):
    request_limiter.check(client_key(request))
    w = resolve_token(db, token)
    db.add(GuestRequest(wedding_id=w.id, message=body.message, contact=body.contact))
    db.commit()
    return {"ok": True}
