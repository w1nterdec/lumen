"""Calendar routes — Phase 2 (local calendar provider, plan p9).

Direct user actions (explicit create/update/delete in the UI);
agent-initiated writes go through tasks + approvals. Updates
snapshot the previous values first so undo can restore them.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..connectors import ConnectorError, ConnectorNotConfigured, get_connector
from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..models import CalendarEvent, User
from ..schemas import CalendarEventCreateRequest, CalendarEventResponse

router = APIRouter(prefix="/calendar", tags=["calendar"])


def _out(e: CalendarEvent) -> CalendarEventResponse:
    return CalendarEventResponse(
        id=e.id, title=e.title,
        start_at=e.start_at.isoformat(), end_at=e.end_at.isoformat(),
        description=e.description, created_at=e.created_at.isoformat(),
    )


@router.get("/events", response_model=list[CalendarEventResponse])
def list_events(start: str | None = None, end: str | None = None, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        conn = get_connector(db, current_user.id, "calendar")
        out = conn.execute("calendar.freebusy", {
            "start": start or "2000-01-01T00:00:00+00:00",
            "end": end or "2100-01-01T00:00:00+00:00",
        }, "list-events")
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    rows = {r["id"]: r for r in out["events"]}
    events = scoped_query(db, CalendarEvent, current_user.id).filter(CalendarEvent.id.in_(rows.keys())).all() if rows else []
    return [_out(e) for e in events]


@router.post("/events", response_model=CalendarEventResponse, status_code=status.HTTP_201_CREATED)
def create_event(payload: CalendarEventCreateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    import uuid

    try:
        conn = get_connector(db, current_user.id, "calendar")
        out = conn.execute("calendar.create_event", payload.model_dump(), f"user:{uuid.uuid4().hex}")
    except (ConnectorNotConfigured, ConnectorError) as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    row = db.query(CalendarEvent).filter(CalendarEvent.id == out["event_id"]).first()
    return _out(row)


@router.patch("/events/{event_id}", response_model=CalendarEventResponse)
def update_event(event_id: str, payload: CalendarEventCreateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        conn = get_connector(db, current_user.id, "calendar")
        conn.execute("calendar.update_event", {"event_id": event_id, **payload.model_dump()}, f"update:{event_id}")
    except (ConnectorNotConfigured, ConnectorError) as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    row = scoped_query(db, CalendarEvent, current_user.id).filter(CalendarEvent.id == event_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="event not found")
    return _out(row)


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_event(event_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        conn = get_connector(db, current_user.id, "calendar")
        conn.execute("calendar.delete_event", {"event_id": event_id}, f"delete:{event_id}")
    except (ConnectorNotConfigured, ConnectorError) as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
