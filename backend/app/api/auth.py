import io
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.config import settings
from app.core.permissions import user_permissions
from app.core.mailer import email_enabled, send_email
from app.core.rate_limit import RateLimiter, client_key, login_limiter
from app.core.security import (COOKIE, create_session, current_session, hash_password, hash_token, new_token,
                               validate_password_strength, verify_password)
from app.db.models import AuthSession, User
from app.db.session import get_db, new_id, utcnow
from app.services import images

MAX_LOGO_BYTES = 10 * 1024 * 1024

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class AcceptInviteIn(BaseModel):
    token: str
    password: str


def _set_cookie(response: Response, token: str):
    response.set_cookie(COOKIE, token, httponly=True, secure=settings.cookie_secure, samesite="lax",
                        max_age=settings.session_absolute_hours * 3600, path="/")


def _me(db: Session, s: AuthSession) -> dict:
    u = s.user
    p = u.profile
    return {
        "id": u.id,
        "email": u.email,
        "role": u.role.name,
        "display_name": p.display_name if p else None,
        "phone": p.phone if p else None,
        "studio_name": p.studio_name if p else None,
        "studio_logo_url": f"/api/auth/studio-logo?v={p.logo_asset_id}" if (p and p.logo_asset_id) else None,
        "permissions": sorted(user_permissions(db, u)),
        "csrf_token": s.csrf_token,
    }


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    login_limiter.check(client_key(request))
    generic = HTTPException(401, "Email or password is incorrect.")
    user = db.query(User).filter_by(email=body.email.lower()).first()
    now = utcnow()
    if user and user.locked_until and user.locked_until > now:
        raise HTTPException(423, "Too many failed attempts. Try again later.")
    ok = verify_password(body.password, user.password_hash if user else None)
    if not user or not ok:
        if user:
            user.failed_logins += 1
            if user.failed_logins >= settings.max_failed_logins:
                user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
                user.failed_logins = 0
            db.commit()
        audit(db, "auth.login_failed", user.id if user else None, "user", user.id if user else None, request=request)
        raise generic
    if user.status == "invited":
        raise HTTPException(403, "This account is waiting for a new password. Use the link your administrator sent you.")
    if user.status != "active":
        raise HTTPException(403, "This account is not active. Contact your administrator.")
    user.failed_logins, user.locked_until, user.last_login = 0, None, now
    token, s = create_session(db, user)
    db.commit()
    audit(db, "auth.login", user.id, "user", user.id, request=request)
    _set_cookie(response, token)
    return _me(db, s)


@router.post("/logout")
def logout(request: Request, response: Response, s: AuthSession = Depends(current_session),
           db: Session = Depends(get_db)):
    audit(db, "auth.logout", s.user_id, "user", s.user_id, request=request)
    db.delete(s)
    db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(s: AuthSession = Depends(current_session), db: Session = Depends(get_db)):
    return _me(db, s)


@router.post("/accept-invite")
def accept_invite(body: AcceptInviteIn, request: Request, db: Session = Depends(get_db)):
    login_limiter.check(client_key(request))
    validate_password_strength(body.password)
    user = db.query(User).filter_by(invite_token_hash=hash_token(body.token)).first()
    if not user or user.status != "invited" or not user.invite_expires_at or user.invite_expires_at < utcnow():
        raise HTTPException(400, "This invitation link is invalid or has expired.")
    user.password_hash = hash_password(body.password)
    user.status, user.invite_token_hash, user.invite_expires_at = "active", None, None  # single use
    db.commit()
    audit(db, "auth.invite_accepted", user.id, "user", user.id, request=request)
    return {"ok": True}


# ---- self-service password reset ------------------------------------------------------------
forgot_ip_limiter = RateLimiter(limit=5, window_s=3600)
forgot_email_limiter = RateLimiter(limit=3, window_s=3600)


class ForgotIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str
    password: str


def _delivery() -> str:
    if email_enabled():
        return "email"
    return "console" if settings.app_env != "production" else "none"


@router.post("/forgot-password")
def forgot_password(body: ForgotIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Always answers the same way, so nobody can use this to find out who has an account."""
    forgot_ip_limiter.check(client_key(request))
    email = body.email.lower()
    forgot_email_limiter.check(email)
    user = db.query(User).filter_by(email=email).first()
    if user and user.status == "active":
        token = new_token()
        user.invite_token_hash, user.invite_expires_at = hash_token(token), utcnow() + timedelta(hours=1)
        db.commit()
        audit(db, "auth.password_reset_requested", user.id, "user", user.id, request=request)
        link = f"{settings.frontend_origin.rstrip('/')}/reset-password/{token}"
        background.add_task(send_email, user.email, "Reset your WedSnap password",
                            f"Someone asked to reset the password for this WedSnap account.\n\nChoose a new password here "
                            f"(the link works once and lasts 1 hour):\n{link}\n\nIf this was not you, ignore this email.")
    return {"ok": True, "delivery": _delivery()}


def _reset_user(db: Session, token: str):
    user = db.query(User).filter_by(invite_token_hash=hash_token(token)).first()
    ok = bool(user and user.status == "active" and user.invite_expires_at and user.invite_expires_at > utcnow())
    return user if ok else None


@router.get("/reset/{token}")
def check_reset(token: str, request: Request, db: Session = Depends(get_db)):
    login_limiter.check(client_key(request))
    return {"valid": _reset_user(db, token) is not None}


@router.post("/reset-password")
def reset_password(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    login_limiter.check(client_key(request))
    validate_password_strength(body.password)
    user = _reset_user(db, body.token)
    if not user:
        raise HTTPException(400, "This reset link is invalid or has expired. Please ask for a new one.")
    user.password_hash = hash_password(body.password)
    user.invite_token_hash, user.invite_expires_at = None, None          # single use
    user.failed_logins, user.locked_until = 0, None
    db.query(AuthSession).filter_by(user_id=user.id).delete()           # sign out everywhere
    db.commit()
    audit(db, "auth.password_reset", user.id, "user", user.id, request=request)
    return {"ok": True}

@router.get("/invite/{token}")
def check_invite(token: str, request: Request, db: Session = Depends(get_db)):
    login_limiter.check(client_key(request))
    user = db.query(User).filter_by(invite_token_hash=hash_token(token)).first()
    ok = bool(user and user.status == "invited" and user.invite_expires_at and user.invite_expires_at > utcnow())
    return {"valid": ok}


# ---- account settings (password, profile, sessions, studio logo) ----------------------------
class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str


class ProfilePatch(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=120)
    phone: str | None = Field(None, max_length=30)
    studio_name: str | None = Field(None, max_length=120)


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, s: AuthSession = Depends(current_session),
                    db: Session = Depends(get_db)):
    u = s.user
    if not verify_password(body.current_password, u.password_hash):
        raise HTTPException(400, "Your current password is incorrect.")
    validate_password_strength(body.new_password)
    if body.new_password == body.current_password:
        raise HTTPException(422, "Choose a new password different from your current password.")
    u.password_hash = hash_password(body.new_password)
    # Sign out all other devices while keeping this session active.
    revoked = db.query(AuthSession).filter(AuthSession.user_id == u.id, AuthSession.id != s.id).delete()
    db.commit()
    audit(db, "auth.password_changed", u.id, "user", u.id, reason=f"revoked={revoked}", request=request)
    return {"ok": True, "signed_out_others": revoked}


@router.patch("/profile")
def update_profile(body: ProfilePatch, request: Request, s: AuthSession = Depends(current_session),
                   db: Session = Depends(get_db)):
    p = s.user.profile
    if not p:
        raise HTTPException(422, "Profile details are only available for photographer accounts.")
    changes = body.model_dump(exclude_unset=True)
    if "display_name" in changes:
        val = (changes["display_name"] or "").strip()
        if not val:
            raise HTTPException(422, "Display name cannot be empty.")
        p.display_name = val
    if "phone" in changes:
        p.phone = (changes["phone"] or "").strip() or None
    if "studio_name" in changes:
        p.studio_name = (changes["studio_name"] or "").strip() or None
    db.commit()
    audit(db, "profile.updated", s.user_id, "user", s.user_id, reason=",".join(sorted(changes)), request=request)
    return _me(db, s)


@router.get("/sessions")
def list_sessions(s: AuthSession = Depends(current_session), db: Session = Depends(get_db)):
    now = utcnow()
    idle_cutoff = now - timedelta(minutes=settings.session_idle_minutes)
    rows = (db.query(AuthSession)
            .filter(AuthSession.user_id == s.user_id, AuthSession.expires_at > now, AuthSession.last_seen > idle_cutoff)
            .order_by(AuthSession.last_seen.desc()).all())
    return {
        "active_count": len(rows),
        "sessions": [{"id": r.id, "created_at": r.created_at, "last_seen": r.last_seen, "is_current": r.id == s.id}
                     for r in rows],
    }


@router.delete("/sessions/others")
def revoke_other_sessions(request: Request, s: AuthSession = Depends(current_session), db: Session = Depends(get_db)):
    revoked = db.query(AuthSession).filter(AuthSession.user_id == s.user_id, AuthSession.id != s.id).delete()
    db.commit()
    audit(db, "auth.sessions_revoked", s.user_id, "user", s.user_id, reason=f"revoked={revoked}", request=request)
    return {"ok": True, "revoked": revoked}


def _safe_asset(folder: str, filename: str | None) -> Path | None:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    root = Path(folder).resolve()
    p = (root / filename).resolve()
    if p.parent != root or not p.is_file():
        return None
    return p


def _render_logo(src: Path) -> tuple[bytes, str]:
    """Resize logo up to 800px, preserving transparency for PNG/WebP or saving as JPEG."""
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        has_alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
        im.thumbnail((800, 800), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        if has_alpha:
            im.convert("RGBA").save(buf, "PNG", optimize=True)
            return buf.getvalue(), ".png"
        im.convert("RGB").save(buf, "JPEG", quality=90, optimize=True)
        return buf.getvalue(), ".jpg"


@router.post("/studio-logo")
def upload_studio_logo(request: Request, file: UploadFile = File(...), s: AuthSession = Depends(current_session),
                       db: Session = Depends(get_db)):
    p = s.user.profile
    if not p:
        raise HTTPException(422, "Studio logo is only available for photographer accounts.")
    folder = Path(settings.logos_dir)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".incoming-{new_id()}"
    size = 0
    try:
        with open(tmp, "wb") as out:
            while chunk := file.file.read(1 << 20):
                size += len(chunk)
                if size > MAX_LOGO_BYTES:
                    raise HTTPException(422, "Logo must be smaller than 10 MB.")
                out.write(chunk)
        if size == 0:
            raise HTTPException(422, "File is empty.")
        try:
            images.inspect_image(tmp)
        except ValueError as e:
            raise HTTPException(422, str(e))
        data, ext = _render_logo(tmp)
        filename = f"{s.user_id}-{new_id()[:8]}{ext}"
        (folder / filename).write_bytes(data)
        old = _safe_asset(settings.logos_dir, p.logo_asset_id)
        if old:
            old.unlink(missing_ok=True)
        p.logo_asset_id = filename
        db.commit()
        audit(db, "profile.logo_updated", s.user_id, "user", s.user_id, request=request)
        return _me(db, s)
    finally:
        tmp.unlink(missing_ok=True)


@router.get("/studio-logo")
def get_studio_logo(s: AuthSession = Depends(current_session)):
    p = s.user.profile
    path = _safe_asset(settings.logos_dir, p.logo_asset_id if p else None)
    if not path:
        raise HTTPException(404, "No studio logo uploaded.")
    media = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(path, media_type=media, headers={"Cache-Control": "private, max-age=3600"})


@router.delete("/studio-logo")
def delete_studio_logo(request: Request, s: AuthSession = Depends(current_session), db: Session = Depends(get_db)):
    p = s.user.profile
    if not p:
        raise HTTPException(422, "Studio logo is only available for photographer accounts.")
    old = _safe_asset(settings.logos_dir, p.logo_asset_id)
    if old:
        old.unlink(missing_ok=True)
    p.logo_asset_id = None
    db.commit()
    audit(db, "profile.logo_removed", s.user_id, "user", s.user_id, request=request)
    return _me(db, s)