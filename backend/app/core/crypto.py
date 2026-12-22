"""Authenticated encryption for secrets and biometric templates at rest.
Keys are derived from SECRET_KEY per purpose. Losing SECRET_KEY means losing the Drive
connection and every stored face template (photos in Drive are unaffected)."""
import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet

from app.core.config import settings


@lru_cache(maxsize=8)
def _fernet(purpose: str) -> Fernet:
    key = hashlib.sha256(f"wedsnap:{purpose}:{settings.secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(purpose: str, data: bytes) -> bytes:
    return _fernet(purpose).encrypt(data)


def decrypt(purpose: str, token: bytes) -> bytes:
    return _fernet(purpose).decrypt(token)
