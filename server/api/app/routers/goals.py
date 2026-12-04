"""Goal routes — muse alignment.

Goals are user-owned: every endpoint is a direct user action, filtered
by ``current_user.id`` like every other business table (plan p10).
The agent reads goals for context; it never writes them.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..models import Goal, User
from ..schemas import GoalCreateRequest, GoalResponse, GoalUpdateRequest

router = APIRouter(prefix="/goals", tags=["goals"])


def _out(g: Goal) -> GoalResponse:
    return GoalResponse(
        id=g.id, title=g.title, note=g.note, category=g.category,
        status=g.status, tracked=g.tracked,
        created_at=g.created_at.isoformat(), updated_at=g.updated_at.isoformat(),
    )


def _goal_or_404(db: Session, goal_id: str, user: User) -> Goal:
    row = scoped_query(db, Goal, user.id).filter(Goal.id == goal_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="goal not found")
    return row


@router.get("", response_model=list[GoalResponse])
def list_goals(
    include_done: bool = Query(False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = scoped_query(db, Goal, current_user.id)
    if not include_done:
        q = q.filter(Goal.status == "active")
    return [_out(g) for g in q.order_by(Goal.created_at.asc()).all()]


@router.post("", response_model=GoalResponse, status_code=status.HTTP_201_CREATED)
def create_goal(
    payload: GoalCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = Goal(
        user_id=current_user.id,
        title=payload.title,
        note=payload.note,
        category=payload.category,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.patch("/{goal_id}", response_model=GoalResponse)
def update_goal(
    goal_id: str,
    payload: GoalUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _goal_or_404(db, goal_id, current_user)
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(row, field, value)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.post("/{goal_id}/toggle", response_model=GoalResponse)
def toggle_goal(
    goal_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _goal_or_404(db, goal_id, current_user)
    row.status = "done" if row.status == "active" else "active"
    db.commit()
    db.refresh(row)
    return _out(row)


@router.delete("/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_goal(
    goal_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _goal_or_404(db, goal_id, current_user)
    db.delete(row)
    db.commit()