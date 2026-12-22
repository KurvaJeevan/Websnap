"""Short-lived signed photo links: a guest can fetch only photos that were in their own results."""
import hashlib
import hmac
import time

from app.core.config import settings


def _mac(wedding_id: str, photo_id: str, exp: int) -> str:
    msg = f"guest-photo:{wedding_id}:{photo_id}:{exp}".encode()
    return hmac.new(settings.secret_key.encode(), msg, hashlib.sha256).hexdigest()


def sign(wedding_id: str, photo_id: str) -> tuple[int, str]:
    exp = int(time.time()) + settings.signed_url_ttl_minutes * 60
    return exp, _mac(wedding_id, photo_id, exp)


def verify(wedding_id: str, photo_id: str, exp: int, sig: str) -> bool:
    return exp > time.time() and hmac.compare_digest(sig, _mac(wedding_id, photo_id, exp))
