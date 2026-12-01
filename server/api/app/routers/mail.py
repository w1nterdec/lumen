"""Mail routes — Phase 3 (plan p9).

Read-only inbox + draft-only creation. There is deliberately NO
send endpoint in this module — and no ``mail.send`` tool anywhere
in the planner, engine or connectors. A draft is a record the user
reviews in Lumen; sending is done by the user in their own mail app.

Reading needs the mail connector connected (IMAP config per user,
password stored encrypted). Unconnected -> 503, never fake mail.
"""
import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..connectors import ConnectorNotConfigured, get_connector
from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..models import EmailDraft, User
from ..schemas import (
    EmailDraftCreateRequest,
    EmailDraftResponse,
    MailMessageResponse,
)

router = APIRouter(prefix="/mail", tags=["mail"])


def _draft_out(d: EmailDraft) -> EmailDraftResponse:
    try:
        to = json.loads(d.to_json)
    except json.JSONDecodeError:
        to = []
    return EmailDraftResponse(
        id=d.id, to=to, subject=d.subject, body=d.body, status=d.status,
        created_at=d.created_at.isoformat(),
    )


def _mail_conn(db: Session, user: User):
    """The connected IMAP connector, or 503 (never fake mail)."""
    try:
        conn = get_connector(db, user.id, "mail")
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    return conn


@router.get("/messages", response_model=list[MailMessageResponse])
def list_messages(limit: int = 20, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conn = _mail_conn(db, current_user)
    try:
        out = conn.execute("mail.read", {"limit": max(1, min(limit, 100))}, f"list:{current_user.id}")
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    return [
        MailMessageResponse(uid=m["uid"], subject=m["subject"], from_=m["from"], date=m["date"], snippet=m["snippet"])
        for m in out["messages"]
    ]


@router.get("/messages/{uid}", response_model=MailMessageResponse)
def read_message(uid: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conn = _mail_conn(db, current_user)
    try:
        out = conn.execute("mail.read", {"uid": uid}, f"read:{uid}")
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    return MailMessageResponse(
        uid=out["uid"], subject=out["subject"], from_=out["from"],
        date=out["date"], snippet="", body=out["body"],
    )


@router.post("/drafts", response_model=EmailDraftResponse, status_code=status.HTTP_201_CREATED)
def create_draft(payload: EmailDraftCreateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Create a draft. Direct user action — no approval needed, and
    nothing is sent: the draft just sits in the drafts list."""
    draft = EmailDraft(
        user_id=current_user.id,
        to_json=json.dumps([str(a) for a in payload.to], ensure_ascii=False),
        subject=payload.subject, body=payload.body,
    )
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return _draft_out(draft)


@router.get("/drafts", response_model=list[EmailDraftResponse])
def list_drafts(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = scoped_query(db, EmailDraft, current_user.id).order_by(EmailDraft.created_at.desc()).all()
    return [_draft_out(d) for d in rows]


@router.get("/drafts/{draft_id}", response_model=EmailDraftResponse)
def get_draft(draft_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = scoped_query(db, EmailDraft, current_user.id).filter(EmailDraft.id == draft_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="draft not found")
    return _draft_out(row)


@router.delete("/drafts/{draft_id}", response_model=EmailDraftResponse)
def delete_draft(draft_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = scoped_query(db, EmailDraft, current_user.id).filter(EmailDraft.id == draft_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="draft not found")
    out = _draft_out(row)
    db.delete(row)
    db.commit()
    return out
