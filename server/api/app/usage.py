"""Usage metering (Phase 1, plan p7/p10).

Every model call writes one usage_records row, keyed by
(user, date, model, kind) — the table has a unique constraint on that
key, so repeated calls upsert instead of duplicating rows. This is
what replaces the prototype's fake "812 / 1000" numbers: the /usage
endpoint only ever reports rows that were actually recorded.
"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .models import UsageRecord
from .openrouter import ChatUsage


def utc_day() -> str:
    """The billing day is the **UTC** day (README + plan p10 promise it).

    `date.today()` reads the server's local zone, so with TZ=Asia/Shanghai
    every record after 08:00 local lands on "tomorrow" and a user's evening
    calls are billed against the next day's cap.
    """
    return datetime.now(timezone.utc).date().isoformat()


class UsageCapExceeded(Exception):
    """The user's daily model-token cap is hit — new model calls are
    refused with 429 until the next UTC day (Phase 4, plan p10)."""


def daily_tokens_used(db: Session, user_id: str, day: str | None = None) -> int:
    """Prompt + completion tokens recorded for this user today.

    Runs once before *every* model call, so it must be one aggregate query —
    pulling today's rows into Python to `sum()` them grows with usage and
    was the hot path in the cap check.
    """
    day = day or utc_day()
    total = (
        db.query(func.coalesce(func.sum(UsageRecord.tokens_in + UsageRecord.tokens_out), 0))
        .filter(UsageRecord.user_id == user_id, UsageRecord.date == day)
        .scalar()
    )
    return int(total or 0)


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
    today = utc_day()
    key = (
        UsageRecord.user_id == user_id,
        UsageRecord.date == today,
        UsageRecord.model == model,
        UsageRecord.kind == kind,
    )
    inc = {
        UsageRecord.calls: UsageRecord.calls + 1,
        UsageRecord.tokens_in: UsageRecord.tokens_in + max(0, int(prompt_tokens)),
        UsageRecord.tokens_out: UsageRecord.tokens_out + max(0, int(completion_tokens)),
    }

    # 原子自增：原来是「查一行 → 改内存 → commit」，两个并发请求都读到
    # 同一行会丢更新；行不存在时两个请求都 INSERT，唯一约束让其中一个 500。
    if db.query(UsageRecord).filter(*key).update(inc, synchronize_session=False) == 0:
        db.add(UsageRecord(
            user_id=user_id, date=today, model=model, kind=kind,
            calls=1,
            tokens_in=max(0, int(prompt_tokens)),
            tokens_out=max(0, int(completion_tokens)),
        ))
        try:
            db.commit()
        except IntegrityError:
            # 并发下别人先插进去了：回滚后改成自增，不算失败。
            db.rollback()
            db.query(UsageRecord).filter(*key).update(inc, synchronize_session=False)
            db.commit()
    else:
        db.commit()

    return db.query(UsageRecord).filter(*key).first()


def estimate_tokens(text: str) -> int:
    """Rough fallback when the provider returns no usage object.

    ~4 chars per token for mixed Chinese/English text. Only used when
    the API gives us nothing; recorded rows are otherwise exact.
    """
    return max(1, len(text) // 4)
