"""Proactive feed items — muse alignment.

Feed cards record things that actually happened; nothing is invented:

- "task"   — a schedule really fired (recorded at fire time in
  app/scheduler.py, so the card and the audit log agree);
- "digest" — the worker's daily summary, built from real counts
  (today's events, open todos, running tasks, pending approvals).

``source_key`` is unique per user, so a crashed-and-retried worker
never posts the same card twice.
"""
from datetime import datetime

from sqlalchemy.orm import Session

from .models import (
    Approval,
    ApprovalDecision,
    CalendarEvent,
    FeedItem,
    Task,
    TaskStatus,
    Todo,
    User,
    _now,
)


def record_feed_item(
    db: Session,
    user_id: str,
    *,
    title: str,
    body: str,
    kind: str,
    icon: str,
    source_key: str,
    published_at: datetime | None = None,
) -> FeedItem | None:
    """Insert one card; a duplicate source_key is a no-op."""
    exists = (
        db.query(FeedItem)
        .filter(FeedItem.user_id == user_id, FeedItem.source_key == source_key)
        .first()
    )
    if exists is not None:
        return None
    item = FeedItem(
        user_id=user_id,
        title=title,
        body=body,
        kind=kind,
        icon=icon,
        source_key=source_key,
        published_at=published_at or _now(),
    )
    db.add(item)
    return item


def _daily_digest(db: Session, user_id: str, now: datetime) -> tuple[str, str]:
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start.replace(hour=23, minute=59, second=59)

    events_today = (
        db.query(CalendarEvent)
        .filter(
            CalendarEvent.user_id == user_id,
            CalendarEvent.deleted_at.is_(None),
            CalendarEvent.start_at >= day_start,
            CalendarEvent.start_at <= day_end,
        )
        .count()
    )
    open_todos = (
        db.query(Todo)
        .filter(Todo.user_id == user_id, Todo.done.is_(False))
        .count()
    )
    running_tasks = (
        db.query(Task)
        .filter(Task.user_id == user_id, Task.status.in_([TaskStatus.queued, TaskStatus.running]))
        .count()
    )
    pending_approvals = (
        db.query(Approval)
        .filter(Approval.user_id == user_id, Approval.decision == ApprovalDecision.pending)
        .count()
    )

    parts = []
    if events_today:
        parts.append(f"今天有 {events_today} 个日程")
    if open_todos:
        parts.append(f"{open_todos} 条待办未完成")
    if running_tasks:
        parts.append(f"{running_tasks} 个任务在执行中")
    if pending_approvals:
        parts.append(f"{pending_approvals} 条审批等你确认")
    body = "；".join(parts) + "。" if parts else "今天日程和待办都是空的，没有待处理的审批。"
    title = f"{now.month} 月 {now.day} 日 · 每日摘要"
    return title, body


def generate_daily_digests(db: Session, now: datetime | None = None) -> int:
    """Create today's digest card for every user who lacks one.

    Returns the number of cards created. Idempotent per user per day.
    """
    now = now or _now()
    created = 0
    users = db.query(User).all()
    for user in users:
        key = f"digest:{now.date().isoformat()}"
        title, body = _daily_digest(db, user.id, now)
        item = record_feed_item(
            db, user.id,
            title=title, body=body, kind="digest", icon="🗞️", source_key=key,
        )
        if item is not None:
            created += 1
    db.commit()
    return created