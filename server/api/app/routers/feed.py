"""Feed routes — muse alignment.

The feed lists cards that record real events (schedule fired, daily
digest from real counts — see app/feed.py). The only write the user
has is the thumbs reaction; cards themselves are system-generated.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..models import FeedItem, User
from ..schemas import FeedItemResponse, FeedReactionRequest

router = APIRouter(prefix="/feed", tags=["feed"])


def _out(f: FeedItem) -> FeedItemResponse:
    return FeedItemResponse(
        id=f.id, title=f.title, body=f.body, kind=f.kind, icon=f.icon,
        reaction=f.reaction, published_at=f.published_at.isoformat(),
    )


@router.get("", response_model=list[FeedItemResponse])
def list_feed(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        scoped_query(db, FeedItem, current_user.id)
        .order_by(FeedItem.published_at.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    return [_out(f) for f in rows]


@router.post("/{item_id}/react", response_model=FeedItemResponse)
def react_feed_item(
    item_id: str,
    payload: FeedReactionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = scoped_query(db, FeedItem, current_user.id).filter(FeedItem.id == item_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="feed item not found")
    row.reaction = payload.reaction
    db.commit()
    db.refresh(row)
    return _out(row)