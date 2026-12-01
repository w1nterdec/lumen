"""Browser routes — Phase 3 (plan p9).

One endpoint: fetch a public page, get its title + extracted text.
Read-only, no login state, no JavaScript. Refusals (non-public IP,
robots Disallow, non-HTML, upstream failure) are honest 400/502
errors, never an invented page.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..browser import BrowserError, fetch_page
from ..database import get_db
from ..deps import get_current_user
from ..models import User
from ..schemas import BrowserFetchRequest, BrowserFetchResponse

router = APIRouter(prefix="/browser", tags=["browser"])


@router.post("/fetch", response_model=BrowserFetchResponse)
async def fetch_url(payload: BrowserFetchRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # current_user/db are unused for the fetch itself, but the endpoint
    # is authenticated: extraction runs on the user's behalf and is
    # tied to their account, like every other business endpoint.
    try:
        page = await fetch_page(payload.url)
    except BrowserError as exc:
        detail = str(exc)
        code = status.HTTP_400_BAD_REQUEST if (
            "only http" in detail or "refusing" in detail or "robots.txt" in detail
            or "cannot resolve" in detail or "no host" in detail
        ) else status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=code, detail=detail)
    return BrowserFetchResponse(url=page.url, title=page.title, text=page.text, truncated=page.truncated)
