"""Approval routes — Phase 2 (plan p8).

The card is the whole point: every pending approval returned here
carries action, target, params, diff vs previous, revocability +
window, and what rejection does. Approving an expired card is
rejected (410) and the task is cancelled. "Always allow" is only
ever bound to the (connector, action, target) triple on the card
and can be revoked from the history endpoint.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..engine import IllegalTransition, _load_json, decide_approval
from ..models import Approval, ApprovalDecision, User
from ..schemas import ApprovalCardResponse, DecideApprovalRequest

router = APIRouter(prefix="/approvals", tags=["approvals"])


def _card_out(a: Approval) -> ApprovalCardResponse:
    return ApprovalCardResponse(
        id=a.id, task_id=a.task_id, step_id=a.step_id,
        action=a.action_type, target=a.target, risk_level=a.risk_level.value,
        params=_load_json(a.params_json), diff=_load_json(a.diff_json) or None,
        revocable=a.revocable, revoke_window_hours=a.revoke_window_hours,
        rejection_effect=a.rejection_effect,
        requires_second_confirm=a.requires_second_confirm,
        decision=a.decision.value, scope=a.scope,
        expires_at=a.expires_at.isoformat() if a.expires_at else None,
        created_at=a.created_at.isoformat(),
    )


def _approval_or_404(db: Session, approval_id: str, user: User) -> Approval:
    a = scoped_query(db, Approval, user.id).filter(Approval.id == approval_id).first()
    if a is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="approval not found")
    return a


@router.get("", response_model=list[ApprovalCardResponse])
def list_pending_approvals(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        scoped_query(db, Approval, current_user.id)
        .filter(Approval.decision == ApprovalDecision.pending)
        .order_by(Approval.created_at.asc()).all()
    )
    return [_card_out(a) for a in rows]


@router.get("/history", response_model=list[ApprovalCardResponse])
def approval_history(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        scoped_query(db, Approval, current_user.id)
        .filter(Approval.decision != ApprovalDecision.pending)
        .order_by(Approval.created_at.desc()).all()
    )
    return [_card_out(a) for a in rows]


@router.get("/{approval_id}", response_model=ApprovalCardResponse)
def get_approval(approval_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _card_out(_approval_or_404(db, approval_id, current_user))


@router.post("/{approval_id}/approve", response_model=ApprovalCardResponse)
def approve(approval_id: str, payload: DecideApprovalRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = _approval_or_404(db, approval_id, current_user)
    try:
        a = decide_approval(db, a, current_user.id, approve=True, scope=payload.scope, second_confirm=payload.second_confirm)
    except IllegalTransition as exc:
        code = status.HTTP_410_GONE if "expired" in str(exc) else status.HTTP_409_CONFLICT
        raise HTTPException(status_code=code, detail=str(exc))
    return _card_out(a)


@router.post("/{approval_id}/reject", response_model=ApprovalCardResponse)
def reject(approval_id: str, payload: DecideApprovalRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = _approval_or_404(db, approval_id, current_user)
    try:
        a = decide_approval(db, a, current_user.id, approve=False, remember_reject=payload.remember_reject)
    except IllegalTransition as exc:
        code = status.HTTP_410_GONE if "expired" in str(exc) else status.HTTP_409_CONFLICT
        raise HTTPException(status_code=code, detail=str(exc))
    return _card_out(a)


@router.post("/{approval_id}/revoke-grant", response_model=ApprovalCardResponse)
def revoke_grant(approval_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Revoke an "always allow" grant (plan p8: withdrawable any time
    from approval history)."""
    from datetime import datetime, timezone

    a = _approval_or_404(db, approval_id, current_user)
    if a.decision != ApprovalDecision.approved_always:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="only an 'always allow' grant can be revoked")
    if a.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="grant already revoked")
    a.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return _card_out(a)
