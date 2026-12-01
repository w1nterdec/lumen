"""Connector routes — Phase 2 (plan p9).

GET /connectors lists all six prototype types with their real
status — a type with no row is "disconnected", never fake-connected.
connect/revoke work for all six types (calendar, drive, todo,
mail, browser, notes). Revoke deletes stored tokens server-side
and writes an audit log. A notes connector whose authorisation has
lapsed reports "expired" until it is reconnected.
"""
import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..connectors import (
    ALL_CONNECTOR_TYPES,
    ConnectorNotConfigured,
    get_connector,
    get_connector_status,
)
from ..database import get_db
from ..deps import get_current_user
from ..models import User
from ..schemas import ConnectRequest, ConnectorStatusResponse

router = APIRouter(prefix="/connectors", tags=["connectors"])


def _out(s: dict) -> ConnectorStatusResponse:
    return ConnectorStatusResponse(
        type=s["type"], provider=s.get("provider"), status=s["status"],
        scopes=s.get("scopes") or [], expires_at=s.get("expires_at"), note=s.get("note"),
    )


@router.get("", response_model=list[ConnectorStatusResponse])
def list_connectors(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [_out(get_connector_status(db, current_user.id, t)) for t in ALL_CONNECTOR_TYPES]


@router.get("/{connector_type}", response_model=ConnectorStatusResponse)
def get_status(connector_type: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if connector_type not in ALL_CONNECTOR_TYPES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown connector type")
    return _out(get_connector_status(db, current_user.id, connector_type))


@router.post("/{connector_type}/connect", response_model=ConnectorStatusResponse)
def connect(connector_type: str, payload: ConnectRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if connector_type not in ALL_CONNECTOR_TYPES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown connector type")
    try:
        conn = get_connector(db, current_user.id, connector_type)
        conn.authorize(payload.config or None)
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    return _out(get_connector_status(db, current_user.id, connector_type))


@router.post("/{connector_type}/revoke", response_model=ConnectorStatusResponse)
def revoke(connector_type: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if connector_type not in ALL_CONNECTOR_TYPES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown connector type")
    try:
        conn = get_connector(db, current_user.id, connector_type)
        conn.revoke()
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    return _out(get_connector_status(db, current_user.id, connector_type))
