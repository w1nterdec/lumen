"""Email-code login — Phase 1 (plan p12 TODO, now implemented).

Enabled ONLY when a real SMTP provider is configured via env
(SMTP_HOST/USER/PASSWORD/FROM). Without it both endpoints answer 503
and password auth is untouched.

Flow: POST /auth/email-code/request -> 6-digit code by email (10 min,
single-use, max 5 attempts) -> POST /auth/email-code/verify -> JWT
tokens, same shape as password login. Only the SHA-256 hash of a code
is stored; the plaintext code exists only in the email.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..emailer import EmailNotConfiguredError, send_verification_code
from ..models import AuditLog, EmailCode, User
from ..ratelimit import code_request_guard
from ..schemas import EmailCodeRequest, EmailCodeVerifyRequest, TokenResponse
from ..security import create_access_token, create_refresh_token

router = APIRouter(prefix="/auth/email-code", tags=["auth"])

MAX_ATTEMPTS = 5
COOLDOWN_SECONDS = 60


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _as_aware(dt: datetime) -> datetime:
    """SQLite stores datetimes naive; Postgres returns them aware.

    Treat naive values as UTC so expiry/cooldown math works on both.
    """
    if dt is None:
        return dt
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _audit(db: Session, user_id: str | None, action: str, result: str) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            actor=f"user:{user_id}" if user_id else "system",
            action=action,
            result=result,
        )
    )
    db.commit()


@router.post("/request")
def request_code(payload: EmailCodeRequest, request: Request, db: Session = Depends(get_db)):
    # 发码是往外发信：不限流就能被当成邮件轰炸机刷爆 SMTP 配额。
    code_request_guard(request, payload.email)
    if not settings.smtp_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="email-code login is not configured: set SMTP_HOST, SMTP_USER, SMTP_PASSWORD and SMTP_FROM",
        )
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no account with this email")
    now = datetime.now(timezone.utc)
    recent = (
        db.query(EmailCode)
        .filter(
            EmailCode.email == payload.email,
            EmailCode.purpose == "login",
            EmailCode.used_at.is_(None),
            EmailCode.expires_at > now,
        )
        .order_by(EmailCode.created_at.desc())
        .first()
    )
    if recent is not None and (now - _as_aware(recent.created_at)).total_seconds() < COOLDOWN_SECONDS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="code already sent recently; wait a minute before requesting another",
        )
    # Invalidate older unused codes for this email.
    db.query(EmailCode).filter(
        EmailCode.email == payload.email,
        EmailCode.purpose == "login",
        EmailCode.used_at.is_(None),
    ).update({"used_at": now})
    code = f"{secrets.randbelow(10 ** settings.email_code_length):0{settings.email_code_length}d}"
    db.add(
        EmailCode(
            email=payload.email,
            code_hash=_hash(code),
            purpose="login",
            expires_at=now + timedelta(minutes=settings.email_code_ttl_minutes),
        )
    )
    db.commit()
    try:
        send_verification_code(payload.email, code)
    except EmailNotConfiguredError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="email-code login is not configured",
        )
    return {"sent": True, "expires_in_minutes": settings.email_code_ttl_minutes}


@router.post("/verify", response_model=TokenResponse)
def verify_code(payload: EmailCodeVerifyRequest, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    record = (
        db.query(EmailCode)
        .filter(
            EmailCode.email == payload.email,
            EmailCode.purpose == "login",
            EmailCode.used_at.is_(None),
        )
        .order_by(EmailCode.created_at.desc())
        .first()
    )
    if record is None or _as_aware(record.expires_at) <= now:
        _audit(db, None, "email_code_verify", "failed")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="code expired or not found")
    if record.attempts >= MAX_ATTEMPTS:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="too many attempts; request a new code")
    if not hmac.compare_digest(record.code_hash, _hash(payload.code.strip())):
        record.attempts += 1
        db.commit()
        _audit(db, None, "email_code_verify", "failed")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid code")
    record.used_at = now
    db.commit()
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no account with this email")
    _audit(db, user.id, "email_code_verify", "ok")
    return TokenResponse(
access_token=create_access_token(user.id),
refresh_token=create_refresh_token(user.id),
    )
