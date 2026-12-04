"""Proactive ideas ("I could …") — muse alignment.

Every idea card is derived from data that really exists for the user;
nothing is invented. Current sources (all deterministic rules):

- overdue, unfinished todos  -> one rolling suggestion to re-schedule
- calendar events in the next 48h -> one preparation suggestion each
- expired connectors         -> one reconnect suggestion each

``refresh_ideas`` is idempotent: ``source_key`` is unique per user, so
re-running updates the existing card instead of duplicating it. Cards
whose underlying fact disappeared (event passed, todo done) and that
are still untouched (status "suggested") are removed; a dismissed or
accepted card is left alone and never resurrected.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from .models import CalendarEvent, Connector, Idea, Todo, _now


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _derive(db: Session, user_id: str, now: datetime) -> dict[str, dict]:
    """Build the live set of suggestions: source_key -> card fields."""
    derived: dict[str, dict] = {}

    overdue = (
        db.query(Todo)
        .filter(
            Todo.user_id == user_id,
            Todo.done.is_(False),
            Todo.due_at.is_not(None),
            Todo.due_at < now,
        )
        .all()
    )
    if overdue:
        n = len(overdue)
        derived["overdue_todos"] = {
            "title": f"我可以帮你重新排期 {n} 条过期待办",
            "body": "、".join(t.title for t in overdue[:3]) + ("……" if n > 3 else "")
            + f"。共 {n} 条已过期，我可以按你的空闲时间重新排好。",
            "icon": "🗓️",
            "prompt": "帮我重新排期所有过期的待办",
        }

    soon = now + timedelta(hours=48)
    events = (
        db.query(CalendarEvent)
        .filter(
            CalendarEvent.user_id == user_id,
            CalendarEvent.deleted_at.is_(None),
            CalendarEvent.start_at >= now,
            CalendarEvent.start_at <= soon,
        )
        .order_by(CalendarEvent.start_at.asc())
        .limit(5)
        .all()
    )
    for ev in events:
        start = _as_aware(ev.start_at)
        when = start.strftime("%m月%d日 %H:%M") if start else ""
        derived[f"event_prep:{ev.id}"] = {
            "title": f"我可以为「{ev.title}」做准备",
            "body": f"{when} 的日程快到了，我可以提前整理相关资料并设好提醒。",
            "icon": "📅",
            "prompt": f"为日程「{ev.title}」（{when}）做准备并提醒我",
        }

    expired = (
        db.query(Connector)
        .filter(Connector.user_id == user_id, Connector.status == "expired")
        .all()
    )
    for conn in expired:
        derived[f"connector_expired:{conn.type}"] = {
            "title": f"「{conn.type}」连接已过期",
            "body": "授权已经过期，相关能力暂时不可用。我可以引导你完成重连。",
            "icon": "🔗",
            "prompt": None,
        }
    return derived


def refresh_ideas(db: Session, user_id: str) -> None:
    """Sync the ideas table with the currently-live suggestions."""
    now = _now()
    derived = _derive(db, user_id, now)
    existing = db.query(Idea).filter(Idea.user_id == user_id).all()
    by_key = {idea.source_key: idea for idea in existing}

    for key, card in derived.items():
        row = by_key.get(key)
        if row is None:
            db.add(Idea(user_id=user_id, source_key=key, **card))
        elif row.status == "suggested":
            # Keep a live card accurate (e.g. the overdue count changed).
            row.title = card["title"]
            row.body = card["body"]
            row.icon = card["icon"]
            row.prompt = card["prompt"]

    stale = [
        idea
        for idea in existing
        if idea.status == "suggested" and idea.source_key not in derived
    ]
    for idea in stale:
        db.delete(idea)
    db.commit()