"""Schedule routes — Phase 3 (plan p11).

Create/list/delete scheduled tasks; run-now fires immediately.
Firing itself lives in app/scheduler.py and goes through the same
planner + engine as a chat request, so approvals still apply.

Times are UTC: ``time_of_day`` ("HH:MM") and ``next_run_at`` (ISO
8601) are both interpreted as UTC — the API has no per-user
timezone yet, and pretending otherwise would silently fire at the
wrong hour. This is stated in the README.
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..models import Schedule, User, _now
from ..openrouter import get_openrouter_client
from ..scheduler import fire_schedule
from ..schemas import ScheduleCreateRequest, ScheduleResponse

router = APIRouter(prefix="/schedules", tags=["schedules"])


def _out(s: Schedule) -> ScheduleResponse:
    def _aware(dt):
        if dt is None:
            return None
        # SQLite stores datetimes naive; the API's times are UTC.
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()

    return ScheduleResponse(
        id=s.id, prompt=s.prompt, title=s.title, schedule_type=s.schedule_type,
        interval_seconds=s.interval_seconds,
        next_run_at=_aware(s.next_run_at),
        last_run_at=_aware(s.last_run_at),
        last_task_id=s.last_task_id, enabled=s.enabled,
        created_at=_aware(s.created_at),
    )


def _parse_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _compute_next_run(payload: ScheduleCreateRequest, now: datetime) -> datetime:
    if payload.next_run_at:
        return _parse_dt(payload.next_run_at)
    if payload.schedule_type == "daily":
        if not payload.time_of_day:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="daily schedules need time_of_day (HH:MM, UTC)",
            )
        hour, minute = (int(x) for x in payload.time_of_day.split(":"))
        nxt = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        return nxt
    if payload.schedule_type == "interval":
        if not payload.interval_seconds:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="interval schedules need interval_seconds",
            )
        return now + timedelta(seconds=payload.interval_seconds)
    # once, no time given: run at the next worker poll.
    return now


@router.post("", response_model=ScheduleResponse, status_code=status.HTTP_201_CREATED)
def create_schedule(payload: ScheduleCreateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = _now()
    row = Schedule(
        user_id=current_user.id, prompt=payload.prompt, title=payload.title,
        schedule_type=payload.schedule_type,
        interval_seconds=payload.interval_seconds,
        next_run_at=_compute_next_run(payload, now),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.get("", response_model=list[ScheduleResponse])
def list_schedules(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = scoped_query(db, Schedule, current_user.id).order_by(Schedule.next_run_at.asc()).all()
    return [_out(s) for s in rows]


@router.get("/{schedule_id}", response_model=ScheduleResponse)
def get_schedule(schedule_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = scoped_query(db, Schedule, current_user.id).filter(Schedule.id == schedule_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="schedule not found")
    return _out(row)


@router.delete("/{schedule_id}", response_model=ScheduleResponse)
def delete_schedule(schedule_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = scoped_query(db, Schedule, current_user.id).filter(Schedule.id == schedule_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="schedule not found")
    out = _out(row)
    db.delete(row)
    db.commit()
    return out


@router.post("/{schedule_id}/run-now", response_model=ScheduleResponse)
async def run_now(schedule_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
                  client=Depends(get_openrouter_client)):
    row = scoped_query(db, Schedule, current_user.id).filter(Schedule.id == schedule_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="schedule not found")
    if not row.enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="schedule is disabled")
    task = await fire_schedule(db, row, client)
    db.refresh(row)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="could not plan this schedule's prompt (no model key and no rule-based plan matches); the schedule was deferred one hour",
        )
    return _out(row)
