"""Fernet encryption for connector credentials at rest (plan p9).

Key comes from env CREDENTIALS_FERNET_KEY. If unset in development a
fresh ephemeral key is generated per process and a warning is logged —
that means tokens cannot survive a restart, which is the safe default.
Production MUST set the key; the app refuses to start in production
without one.
"""
import logging
import os

from cryptography.fernet import Fernet, InvalidToken

from .config import settings

logger = logging.getLogger(__name__)


def _load_fernet() -> Fernet:
    key = settings.credentials_fernet_key or os.environ.get("CREDENTIALS_FERNET_KEY", "")
    if key:
        return Fernet(key.encode("utf-8"))
    if settings.is_production:
        raise RuntimeError("CREDENTIALS_FERNET_KEY must be set in production")
    logger.warning("CREDENTIALS_FERNET_KEY unset — using an ephemeral dev key; stored tokens will not survive restart")
    return Fernet(Fernet.generate_key())


fernet = _load_fernet()


def encrypt_token(plaintext: str) -> bytes:
    return fernet.encrypt(plaintext.encode("utf-8"))


def decrypt_token(ciphertext: bytes) -> str:
    try:
        return fernet.decrypt(ciphertext).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("stored credential cannot be decrypted (wrong key?)") from exc
