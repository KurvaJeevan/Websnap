import base64
import hashlib
import hmac
import io

import qrcode
from qrcode.constants import ERROR_CORRECT_M

from app.core.config import settings


def token_for(qr_id: str) -> str:
    """Derive the guest token from the QR row id and SECRET_KEY, so only a hash needs storing
    and the photographer can re-download the same QR later. Revoking = marking the row revoked.
    NOTE: rotating SECRET_KEY invalidates every printed QR code."""
    mac = hmac.new(settings.secret_key.encode(), b"wedsnap-qr:" + qr_id.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def guest_url(token: str) -> str:
    return f"{settings.guest_base_url.rstrip('/')}/g/{token}"


def png_bytes(url: str) -> bytes:
    img = qrcode.make(url, error_correction=ERROR_CORRECT_M, box_size=12, border=3)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
