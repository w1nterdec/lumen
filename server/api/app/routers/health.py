"""Health — Phase 4 (plan p11).

/health now reports real dependency checks, not just "ok":
database (a SELECT 1) and redis (PING). The API is "ok" only when
the database answers; Redis down is "degraded" (the API falls back
to in-process task execution, see app/engine.py) rather than a
hard failure. A monitoring check should alert on status != "ok"
for more than a few minutes and on "degraded" persisting.
"""
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db

router = APIRouter(tags=["health"])


def _check_db(db: Session) -> dict:
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as exc:  # noqa: BLE001 — health must report, not raise
        return {"status": "error", "detail": str(exc)[:200]}


def _check_redis() -> dict:
    try:
        import redis

        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
        if client.ping():
            return {"status": "ok"}
        return {"status": "error", "detail": "ping returned false"}
    except Exception as exc:  # noqa: BLE001 — health must report, not raise
        return {"status": "unavailable", "detail": str(exc)[:200]}


@router.get("/health")
def health(db: Session = Depends(get_db)):
    db_check = _check_db(db)
    redis_check = _check_redis()
    status = "ok" if db_check["status"] == "ok" and redis_check["status"] == "ok" else "degraded"
    if db_check["status"] != "ok":
        status = "error"
    return {
        "status": status,
        "service": "lumen-api",
        "version": "0.5.0",
        "phase": 4,
        "checks": {"database": db_check, "redis": redis_check},
    }
