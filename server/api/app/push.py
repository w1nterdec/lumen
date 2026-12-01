"""Push notifications — Phase 2 (plan p10/p11).

Only the abstraction ships in Phase 2: approval-pending and
task-done/failed events are emitted and durably recorded in the
audit log (action ``push.<event>``). No push provider is signed up
for and no real push is sent — FCM / Jiguang remain TODO provider
hooks behind ``PushProvider``. A provider that is added later only
has to implement ``send``; the engine never changes.
"""
import json
import logging
from abc import ABC, abstractmethod

from sqlalchemy.orm import Session

from .config import settings
from .models import AuditLog, _now

logger = logging.getLogger(__name__)


class PushProvider(ABC):
    @abstractmethod
    def send(self, user_id: str, event: str, payload: dict) -> None:
        raise NotImplementedError


class NullPushProvider(PushProvider):
    """Records the event, sends nothing. This is the Phase 2 provider."""

    def send(self, user_id: str, event: str, payload: dict) -> None:
        logger.info("push (null provider) user=%s event=%s payload=%s", user_id, event, payload)


def get_push_provider() -> PushProvider:
    if settings.push_provider == "null":
        return NullPushProvider()
    # Any other value is an unconfigured provider: fail loudly, never
    # silently pretend a push went out.
    raise RuntimeError(f"push provider '{settings.push_provider}' is not configured")


def emit_push(db: Session, user_id: str, event: str, payload: dict) -> None:
    """Emit + durably record a push event (audit log is append-only)."""
    get_push_provider().send(user_id, event, payload)
    db.add(AuditLog(
        user_id=user_id,
        actor="system",
        action=f"push.{event}",
        target_type="user",
        target_id=user_id,
        result="ok",
        detail_json=json.dumps(payload, ensure_ascii=False),
    ))
    db.commit()
