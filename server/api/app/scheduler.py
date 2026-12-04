"""Scheduled tasks (Phase 3, plan p11).

The worker polls for due schedules (see server/worker/main.py) and
calls ``run_due_schedules``; firing a schedule creates a real task
through the same planner + engine as a chat request, so approval
gates still apply and nothing is silently executed. Push is still
the null provider (Phase 2): the firing is recorded in the audit log
and emitted as a push event that goes nowhere yet.

Rescheduling after a fire:
- once: disabled (it was a one-off);
- daily: next_run_at += 1 day;
- interval: next_run_at += interval_seconds.

If planning fails (e.g. no model key and an unknown prompt), the
schedule is NOT fired and NOT disabled: next_run_at is pushed one
hour out and the failure is audited, so a bad prompt can never
hot-loop the worker.
"""
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from .engine import create_task, run_task
from .models import Schedule, User, _now
from .planner import PlannerError, plan_task
from .usage import UsageCapExceeded
from .push import emit_push
from .queue import enqueue_task


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _audit(db: Session, user_id: str, action: str, target_id: str, result: str, detail: dict | None = None) -> None:
    from .models import AuditLog

    db.add(AuditLog(
        user_id=user_id, actor="system", action=action, target_type="schedule",
        target_id=target_id, result=result,
        detail_json=json.dumps(detail or {}, ensure_ascii=False),
    ))
    db.commit()


def _advance(schedule: Schedule, now: datetime) -> None:
    if schedule.schedule_type == "once":
        schedule.enabled = False
    elif schedule.schedule_type == "daily":
        nxt = _as_aware(schedule.next_run_at) or now
        schedule.next_run_at = nxt + timedelta(days=1)
    elif schedule.schedule_type == "interval":
        nxt = _as_aware(schedule.next_run_at) or now
        step = schedule.interval_seconds or 3600
        # If the schedule fell far behind, jump forward from now
        # instead of firing once per missed interval.
        schedule.next_run_at = max(nxt + timedelta(seconds=step), now + timedelta(seconds=step))
    schedule.last_run_at = now
    schedule.updated_at = now


async def fire_schedule(db: Session, schedule: Schedule, client) -> object | None:
    """Fire one due schedule: plan + create + start a real task.
    Returns the created task, or None when planning failed (the
    schedule is then deferred one hour, see run_due_schedules)."""
    user = db.query(User).filter(User.id == schedule.user_id).first()
    if user is None:
        schedule.enabled = False
        db.commit()
        return None
    now = _now()
    try:
        title, steps = await plan_task(db, user, schedule.prompt, client)
    except (PlannerError, UsageCapExceeded) as exc:
        # Cap hit: deferring an hour is the right behaviour — the
        # schedule must not burn tokens it is not allowed to spend,
        # and must not hot-loop either.
        schedule.next_run_at = now + timedelta(hours=1)
        schedule.updated_at = now
        db.commit()
        _audit(db, schedule.user_id, "schedule.failed", schedule.id, "failed",
               {"prompt": schedule.prompt, "error": str(exc)})
        return None
    task = create_task(db, schedule.user_id, schedule.title or title, steps)
    schedule.last_task_id = task.id
    _advance(schedule, now)
    # Muse alignment: the firing also surfaces in the proactive feed.
    # source_key is the task id, so a retried fire never duplicates.
    from .feed import record_feed_item

    record_feed_item(
        db, schedule.user_id,
        title=task.title,
        body=f"定时任务已启动，正在按计划执行。",
        kind="task", icon="⏰", source_key=f"schedfire:{task.id}",
    )
    db.commit()
    _audit(db, schedule.user_id, "schedule.fired", schedule.id, "ok",
           {"task_id": task.id, "title": task.title})
    emit_push(db, schedule.user_id, "schedule.fired",
              {"schedule_id": schedule.id, "task_id": task.id, "title": task.title})
    if not enqueue_task(task.id):
        run_task(db, task.id)
    return task


async def run_due_schedules(db: Session, client, now: datetime | None = None) -> list[dict]:
    """Fire every enabled schedule whose next_run_at has passed.
    Returns one result dict per due schedule (fired or deferred)."""
    now = _as_aware(now) or _now()
    due = (
        db.query(Schedule)
        .filter(Schedule.enabled.is_(True), Schedule.next_run_at <= now)
        .order_by(Schedule.next_run_at.asc())
        .all()
    )
    results = []
    for schedule in due:
        task = await fire_schedule(db, schedule, client)
        results.append({
            "schedule_id": schedule.id,
            "fired": task is not None,
            "task_id": task.id if task is not None else None,
        })
    return results
