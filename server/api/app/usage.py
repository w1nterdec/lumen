"""Usage metering (Phase 1, plan p7/p10).

Every model call writes one usage_records row, keyed by
(user, date, model, kind) — the table has a unique constraint on that
key, so repeated calls upsert instead of duplicating rows. This is
what replaces the prototype's fake "812 / 1000" numbers: the /usage
endpoint only ever reports rows that were actually recorded.
"""
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from .config import settings
from .models import UsageRecord
from .openrouter import ChatUsage


class UsageCapExceeded(Exception):
    """The user's daily model-token cap is hit — new model calls are
    refused with 429 until the next UTC day (Phase 4, plan p10)."""


def daily_tokens_used(db: Session, user_id: str, day: str | None = None) -> int:
    """Prompt + completion tokens recorded for this user today."""
    day = day or date.today().isoformat()
    rows = (
        db.query(UsageRecord)
        .filter(UsageRecord.user_id == user_id, UsageRecord.date == day)
        .all()
    )
    return sum(r.tokens_in + r.tokens_out for r in rows)


def check_daily_cap(db: Session, user_id: str) -> None:
    """Raise UsageCapExceeded if the free-tier daily cap is reached.

    cap == 0 means unlimited (documented in config.py). Call this
    immediately before every model call — chat, planner, and the
    engine's report-generation helper — so the cap is a real
    circuit-breaker, not a number shown after the fact.
    """
    cap = settings.daily_token_cap
    if cap <= 0:
        return
    if daily_tokens_used(db, user_id) >= cap:
        raise UsageCapExceeded(
            f"daily model-token cap reached ({cap} tokens/day on the "
            f"{settings.free_plan_name} plan); try again tomorrow"
        )


def record_usage(
    db: Session,
    user_id: str,
    model: str,
    kind: str,
    usage: Optional[ChatUsage] = None,
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
) -> UsageRecord:
    if usage is not None:
        prompt_tokens = usage.prompt_tokens
        completion_tokens = usage.completion_tokens
    today = date.today().isoformat()
    row = (
        db.query(UsageRecord)
        .filter(
            UsageRecord.user_id == user_id,
            UsageRecord.date == today,
            UsageRecord.model == model,
            UsageRecord.kind == kind,
        )
        .first()
    )
    if row is None:
        row = UsageRecord(
            user_id=user_id, date=today, model=model, kind=kind,
            calls=0, tokens_in=0, tokens_out=0,
        )
        db.add(row)
    row.calls += 1
    row.tokens_in += max(0, int(prompt_tokens))
    row.tokens_out += max(0, int(completion_tokens))
    db.commit()
    db.refresh(row)
    return row


def estimate_tokens(text: str) -> int:
    """Rough fallback when the provider returns no usage object.

    ~4 chars per token for mixed Chinese/English text. Only used when
    the API gives us nothing; recorded rows are otherwise exact.
    """
    return max(1, len(text) // 4)
