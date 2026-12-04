"""Idea routes — muse alignment.

GET /ideas lazily refreshes the suggestions from real user data (see
app/ideas.py) before listing, so the page is always current and no
seeding is ever needed. Accept returns the idea's concrete ``prompt`` —
the client drops it into a chat or task; the backend only records the
decision. Dismiss removes the card from the list (it stays in the DB
with status "dismissed" so the same fact never resurfaces).
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..ideas import refresh_ideas
from ..models import Idea, User
from ..schemas import IdeaResponse

router = APIRouter(prefix="/ideas", tags=["ideas"])


def _out(i: Idea) -> IdeaResponse:
    return IdeaResponse(
        id=i.id, title=i.title, body=i.body, icon=i.icon,
        status=i.status, prompt=i.prompt,
        created_at=i.created_at.isoformat(),
    )


@router.get("", response_model=list[IdeaResponse])
def list_ideas(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    refresh_ideas(db, current_user.id)
    rows = (
        scoped_query(db, Idea, current_user.id)
        .filter(Idea.status == "suggested")
        .order_by(Idea.created_at.desc())
        .all()
    )
    return [_out(i) for i in rows]


@router.post("/{idea_id}/accept", response_model=IdeaResponse)
def accept_idea(
    idea_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = scoped_query(db, Idea, current_user.id).filter(Idea.id == idea_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="idea not found")
    row.status = "accepted"
    db.commit()
    db.refresh(row)
    return _out(row)


@router.post("/{idea_id}/dismiss", response_model=IdeaResponse)
def dismiss_idea(
    idea_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = scoped_query(db, Idea, current_user.id).filter(Idea.id == idea_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="idea not found")
    row.status = "dismissed"
    db.commit()
    db.refresh(row)
    return _out(row)