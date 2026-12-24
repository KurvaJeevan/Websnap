import hashlib
import hmac
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import AuthSession, User
from app.db.session import get_db, utcnow

COOKIE = "wedsnap_session"
_ph = PasswordHasher()
# Used to equalise timing when the email does not exist.
_DUMMY = _ph.hash("not-a-real-password")


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, hashed: str | None) -> bool:
    try:
        return _ph.verify(hashed or _DUMMY, pw) and hashed is not None
    except (VerifyMismatchError, InvalidHashError):
        return False


def validate_password_strength(pw: str):
    if len(pw) < 8:
        raise HTTPException(422, "Password must be at least 8 characters.")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def create_session(db: Session, user: User) -> tuple[str, AuthSession]:
    token = new_token()
    s = AuthSession(
        user_id=user.id, token_hash=hash_token(token), csrf_token=new_token(),
        expires_at=utcnow() + timedelta(hours=settings.session_absolute_hours),
    )
    db.add(s)
    return token, s


def current_session(request: Request, db: Session = Depends(get_db)) -> AuthSession:
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Not signed in.")
    s = db.query(AuthSession).filter_by(token_hash=hash_token(token)).first()
    now = utcnow()
    if not s or s.expires_at < now or now - s.last_seen > timedelta(minutes=settings.session_idle_minutes):
        if s:
            db.delete(s)
            db.commit()
        raise HTTPException(401, "Session expired. Please sign in again.")
    if s.user.status != "active":
        raise HTTPException(401, "Account is not active.")
    # CSRF: every state-changing request must echo the per-session token.
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        sent = request.headers.get("x-csrf-token", "")
        if not hmac.compare_digest(sent, s.csrf_token):
            raise HTTPException(403, "Invalid CSRF token.")
    # Throttle last_seen writes to once per minute so parallel thumbnail GETs don't
    # contend on the same auth_sessions row lock in PostgreSQL (Neon).
    if now - s.last_seen >= timedelta(seconds=60):
        s.last_seen = now
        db.commit()
    return s


def current_user(s: AuthSession = Depends(current_session)) -> User:
    return s.user
