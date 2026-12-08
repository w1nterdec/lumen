"""Auth routes — Phase 0: register / login / refresh / me.

TODO (Phase 1): email + verification-code login. No email provider is
invented here; password auth is the Phase 0 scaffold.
"""
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from .. import revocation
from ..database import get_db
from ..deps import get_current_user
from ..models import AuditLog, User
from ..ratelimit import login_guard, register_guard
from ..schemas import LoginRequest, RefreshRequest, RegisterRequest, TokenResponse, UserResponse
from ..security import (
    REFRESH,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _audit(db: Session, user_id: str | None, action: str, result: str) -> None:
    db.add(AuditLog(user_id=user_id, actor=f"user:{user_id}" if user_id else "system", action=action, result=result))
    db.commit()


def _tokens(user: User) -> TokenResponse:
    # jti 登记在 security.create_refresh_token 内部完成，这里不再重复
    return TokenResponse(
        access_token=create_access_token(user.id),
        refresh_token=create_refresh_token(user.id),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    register_guard(request)
    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="email already registered")
    user = User(email=payload.email, password_hash=hash_password(payload.password), nickname=payload.nickname)
    db.add(user)
    db.commit()
    db.refresh(user)
    _audit(db, user.id, "register", "ok")
    return _tokens(user)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    login_guard(request, payload.email)
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        _audit(db, user.id if user else None, "login", "failed")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid email or password")
    _audit(db, user.id, "login", "ok")
    return _tokens(user)


@router.post("/refresh", response_model=TokenResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)):
    try:
        data = decode_token(payload.refresh_token, REFRESH)
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or expired refresh token")

    # 吊销校验：在册才放行；Redis 不可用时 is_active 返回 None，按放行处理。
    jti = data.get("jti")
    active = revocation.is_active(jti) if jti else None
    if active is False:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="refresh token has been revoked")

    user = db.query(User).filter(User.id == data["sub"]).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="user not found")

    if jti and active is True:
        revocation.forget(jti)  # 旋转：旧 token 只能用一次
    return _tokens(user)


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)):
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        nickname=current_user.nickname,
        membership_level=current_user.membership_level,
        created_at=current_user.created_at.isoformat(),
    )
