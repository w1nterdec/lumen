"""Todo routes — Phase 2 (Lumen-owned todos, plan p9).

Direct user actions; the agent path goes through the task engine
(todo.create / todo.complete steps, L1, approval-gated).
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..connectors import ConnectorNotConfigured, get_connector
from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..models import Todo, User
from ..schemas import TodoCreateRequest, TodoResponse

router = APIRouter(prefix="/todos", tags=["todos"])


def _out(t: Todo) -> TodoResponse:
    return TodoResponse(
        id=t.id, title=t.title, done=t.done,
        due_at=t.due_at.isoformat() if t.due_at else None,
        created_at=t.created_at.isoformat(),
    )


@router.get("", response_model=list[TodoResponse])
def list_todos(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [_out(t) for t in scoped_query(db, Todo, current_user.id).order_by(Todo.created_at.asc()).all()]


@router.post("", response_model=TodoResponse, status_code=status.HTTP_201_CREATED)
def create_todo(payload: TodoCreateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        conn = get_connector(db, current_user.id, "todo")
        out = conn.execute("todo.create", {"title": payload.title, "source": "user"}, f"user:{payload.title}")
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    row = db.query(Todo).filter(Todo.id == out["todo_id"]).first()
    if payload.due_at:
        dt = datetime.fromisoformat(payload.due_at)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        row.due_at = dt
        db.commit()
    return _out(row)


@router.post("/{todo_id}/complete", response_model=TodoResponse)
def complete_todo(todo_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        conn = get_connector(db, current_user.id, "todo")
        conn.execute("todo.complete", {"todo_id": todo_id}, f"complete:{todo_id}")
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    row = scoped_query(db, Todo, current_user.id).filter(Todo.id == todo_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="todo not found")
    return _out(row)


@router.delete("/{todo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_todo(todo_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = scoped_query(db, Todo, current_user.id).filter(Todo.id == todo_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="todo not found")
    db.delete(row)
    db.commit()
