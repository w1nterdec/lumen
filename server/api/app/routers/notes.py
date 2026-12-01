"""Notes routes — Phase 4 (plan p9).

Direct user actions on their own notes (create/read/list/update/
delete). The agent's task steps use the same actions through the
notes connector, so approvals still apply there — these routes are
the user acting directly, like the drive/todo routes.
"""
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..connectors import ConnectorError, ConnectorNotConfigured, get_connector
from ..database import get_db
from ..deps import get_current_user
from ..models import User
from ..schemas import NoteCreateRequest, NoteResponse, NoteUpdateRequest

router = APIRouter(prefix="/notes", tags=["notes"])


def _exec(db: Session, user_id: str, action: str, params: dict, key: str) -> dict:
    try:
        conn = get_connector(db, user_id, "notes")
        return conn.execute(action, params, key)
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except ConnectorError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("", response_model=list[NoteResponse])
def list_notes(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    out = _exec(db, current_user.id, "notes.list", {}, f"list:{uuid.uuid4().hex}")
    return [NoteResponse(id=n["id"], title=n["title"], content=None, updated_at=n["updated_at"]) for n in out["notes"]]


@router.post("", response_model=NoteResponse, status_code=status.HTTP_201_CREATED)
def create_note(payload: NoteCreateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    out = _exec(db, current_user.id, "notes.create", {"title": payload.title, "content": payload.content}, f"create:{uuid.uuid4().hex}")
    read = _exec(db, current_user.id, "notes.read", {"note_id": out["note_id"]}, f"read:{uuid.uuid4().hex}")
    return NoteResponse(id=read["id"], title=read["title"], content=read["content"], updated_at=read.get("updated_at") or "")


@router.get("/{note_id}", response_model=NoteResponse)
def get_note(note_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    read = _exec(db, current_user.id, "notes.read", {"note_id": note_id}, f"read:{uuid.uuid4().hex}")
    return NoteResponse(id=read["id"], title=read["title"], content=read["content"], updated_at=read.get("updated_at") or "")


@router.patch("/{note_id}", response_model=NoteResponse)
def update_note(note_id: str, payload: NoteUpdateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    params: dict = {"note_id": note_id}
    if payload.title is not None:
        params["title"] = payload.title
    if payload.content is not None:
        params["content"] = payload.content
    out = _exec(db, current_user.id, "notes.update", params, f"update:{uuid.uuid4().hex}")
    read = _exec(db, current_user.id, "notes.read", {"note_id": out["note_id"]}, f"read:{uuid.uuid4().hex}")
    return NoteResponse(id=read["id"], title=read["title"], content=read["content"], updated_at=read.get("updated_at") or "")


@router.delete("/{note_id}")
def delete_note(note_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _exec(db, current_user.id, "notes.delete", {"note_id": note_id}, f"delete:{uuid.uuid4().hex}")
    return {"note_id": note_id, "deleted": True}
