"""Auth primitives (Phase 0): bcrypt passwords + JWT access/refresh tokens.

TODO (Phase 1, plan p12): email + verification-code login. That needs a
real email provider, which Phase 0 deliberately does NOT invent — password
auth is the scaffold now, and the code-login path will be added alongside
it, not instead of it.
"""
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from . import revocation
from .config import settings

ACCESS = "access"
REFRESH = "refresh"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def _make_token(user_id: str, token_type: str, expires: timedelta) -> tuple[str, str]:
    """返回 (token, jti)。jti 交给调用方决定是否登记/吊销。"""
    now = datetime.now(timezone.utc)
    jti = secrets.token_hex(16)
    payload = {
        "sub": user_id,
        "type": token_type,
        "jti": jti,
        "iat": now,
        "exp": now + expires,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm), jti


def create_access_token(user_id: str) -> str:
    token, _ = _make_token(user_id, ACCESS, timedelta(minutes=settings.access_token_expire_minutes))
    return token


def create_refresh_token(user_id: str) -> str:
    """签发 refresh token，并**就地登记 jti**。

    登记放在这里而不是各个路由里，是因为签发点不止一处（密码登录 +
    邮箱验证码登录），漏一处那条路径的 token 就永远处于「不在册」状态，
    刷新时会被当成已吊销。
    """
    ttl = timedelta(days=settings.refresh_token_expire_days)
    token, jti = _make_token(user_id, REFRESH, ttl)
    revocation.remember(jti, user_id, int(ttl.total_seconds()))
    return token


def decode_token(token: str, expected_type: str) -> dict:
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"expected {expected_type} token")
    return payload
