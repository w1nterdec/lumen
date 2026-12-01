"""Auth dependency + the user-scoping rule (plan p10).

Every business endpoint must depend on ``get_current_user`` and filter
by ``current_user.id``. No business query may run without a user_id
filter — this is enforced by code review discipline in Phase 0 and by
the query helper below.
"""
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .database import SessionLocal, get_db
from .models import User
from .security import ACCESS, decode_token

bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing access token")
    try:
        payload = decode_token(credentials.credentials, ACCESS)
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or expired token")
    user = db.query(User).filter(User.id == payload["sub"]).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="user not found")
    return user


def scoped_query(db: Session, model, user_id: str):
    """Business queries go through here so user_id filtering is never forgotten."""
    return db.query(model).filter(model.user_id == user_id)


def get_session_factory():
    """Session factory for code that must open its own session (e.g. the
    SSE generator in the chat router, which outlives the request-scoped
    session). Tests override this to point at the test engine."""
    return SessionLocal
