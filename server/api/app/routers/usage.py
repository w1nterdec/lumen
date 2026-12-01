"""Usage endpoint — Phase 1 (plan p7/p10).

Reports only rows actually recorded in usage_records. There is no
quota/subscription math here yet (Phase 4); this is the honest meter
that replaces the prototype's fake "812 / 1000".
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..models import UsageRecord, User
from ..schemas import UsageResponse, UsageRowResponse

router = APIRouter(tags=["usage"])


@router.get("/usage", response_model=UsageResponse)
def get_usage(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        scoped_query(db, UsageRecord, current_user.id)
        .order_by(UsageRecord.date.desc(), UsageRecord.model.asc())
        .all()
    )
    out_rows = [
        UsageRowResponse(
            date=r.date,
            model=r.model,
            kind=r.kind,
            calls=r.calls,
            tokens_in=r.tokens_in,
            tokens_out=r.tokens_out,
        )
        for r in rows
    ]
    return UsageResponse(
        total_calls=sum(r.calls for r in rows),
        total_tokens_in=sum(r.tokens_in for r in rows),
        total_tokens_out=sum(r.tokens_out for r in rows),
        by_model=out_rows,
        rows=out_rows,
    )
