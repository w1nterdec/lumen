"""Account routes — Phase 4 (plan p10/p11).

- GET /me/usage: plan + quota + real recorded usage (per-model
  totals). Free tier is the only plan in Phase 4; there is NO
  payment integration and no card is ever collected — a paid plan
  would only change the numbers in config.
- GET /me/export: a real JSON export of everything the user owns.
  Credentials (connector tokens/passwords) are NEVER exported.
- DELETE /me: deletes the account and ALL its data. Confirmation
  is the user's own email address in the request body — deleting
  without it is rejected (400). Drive + notes files on disk are
  removed too, and refresh/access tokens stop working because the
  user row is gone. One audit row (user_id NULL, email SHA-256
  only, no PII) is kept so the deletion itself is traceable.
"""
import hashlib
import json
import shutil
from collections import defaultdict
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..deps import get_current_user, scoped_query
from .. import revocation
from ..models import (
    Approval,
    AuditLog,
    CalendarEvent,
    Connector,
    Conversation,
    Credential,
    EmailCode,
    EmailDraft,
    File,
    Memory,
    Message,
    Note,
    Schedule,
    Task,
    TaskStep,
    Todo,
    UsageRecord,
    User,
    _now,
)
from ..schemas import AccountDeleteRequest, QuotaResponse, UsageRowResponse
from ..usage import daily_tokens_used

router = APIRouter(tags=["account"])


def _usage_rows(db: Session, user_id: str) -> list[UsageRowResponse]:
    rows = (
        scoped_query(db, UsageRecord, user_id)
        .order_by(UsageRecord.date.desc(), UsageRecord.model.asc())
        .all()
    )
    return [
        UsageRowResponse(
            date=r.date, model=r.model, kind=r.kind,
            calls=r.calls, tokens_in=r.tokens_in, tokens_out=r.tokens_out,
        )
        for r in rows
    ]


@router.get("/me/usage", response_model=QuotaResponse)
def my_usage(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = _usage_rows(db, current_user.id)
    used_today = daily_tokens_used(db, current_user.id)
    cap = settings.daily_token_cap
    return QuotaResponse(
        plan=settings.free_plan_name,
        daily_token_cap=cap,
        tokens_used_today=used_today,
        tokens_remaining_today=None if cap <= 0 else max(0, cap - used_today),
        blocked=bool(cap > 0 and used_today >= cap),
        total_calls=sum(r.calls for r in rows),
        total_tokens_in=sum(r.tokens_in for r in rows),
        total_tokens_out=sum(r.tokens_out for r in rows),
        by_model=rows,
    )


@router.get("/me/export")
def export_me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Full export of the user's data as JSON (downloadable).

    Everything except credentials: no connector tokens or passwords
    are included, ever. Notes include their content (they are the
    user's own notes); files include metadata + storage paths, not
    file bytes — the backup script covers file bytes.
    """
    uid = current_user.id
    convs = scoped_query(db, Conversation, uid).order_by(Conversation.created_at.asc()).all()
    tasks = scoped_query(db, Task, uid).order_by(Task.created_at.asc()).all()

    # 批量取 message / step：原来是「每个会话查一次、每个任务查一次」，
    # 100 个会话的导出要发 100+ 条 SQL。现在固定 2 条。
    msgs_by_conv: dict[str, list[Message]] = defaultdict(list)
    conv_ids = [c.id for c in convs]
    if conv_ids:
        for m in (
            db.query(Message)
            .filter(Message.conversation_id.in_(conv_ids))
            .order_by(Message.created_at.asc())
            .all()
        ):
            msgs_by_conv[m.conversation_id].append(m)

    steps_by_task: dict[str, list[TaskStep]] = defaultdict(list)
    task_ids = [t.id for t in tasks]
    if task_ids:
        for s in (
            db.query(TaskStep)
            .filter(TaskStep.task_id.in_(task_ids))
            .order_by(TaskStep.seq.asc())
            .all()
        ):
            steps_by_task[s.task_id].append(s)

    conversations = [
        {
            "id": c.id,
            "title": c.title,
            "summary": c.summary,
            "created_at": c.created_at.isoformat(),
            "messages": [
                {
                    "id": m.id,
                    "role": m.role,
                    "content": m.content,
                    "model": m.model,
                    "created_at": m.created_at.isoformat(),
                }
                for m in msgs_by_conv.get(c.id, [])
            ],
        }
        for c in convs
    ]

    task_list = [
        {
            "id": t.id,
            "title": t.title,
            "status": t.status.value,
            "created_at": t.created_at.isoformat(),
            "steps": [
                {
                    "seq": s.seq,
                    "kind": s.kind,
                    "status": s.status.value,
                    "input": json.loads(s.input_json) if s.input_json else None,
                    "output": json.loads(s.output_json) if s.output_json else None,
                }
                for s in steps_by_task.get(t.id, [])
            ],
        }
        for t in tasks
    ]
    payload = {
        "exported_at": _now().isoformat(),
        "service": "lumen",
        "user": {
            "id": uid, "email": current_user.email,
            "nickname": current_user.nickname,
            "membership_level": current_user.membership_level,
            "created_at": current_user.created_at.isoformat(),
        },
        "conversations": conversations,
        "tasks": task_list,
        "approvals": [
            {"id": a.id, "action": a.action_type, "target": a.target,
             "risk_level": a.risk_level.value, "decision": a.decision.value,
             "created_at": a.created_at.isoformat()}
            for a in scoped_query(db, Approval, uid).order_by(Approval.created_at.asc()).all()
        ],
        "memories": [
            {"id": m.id, "content": m.content, "kind": m.kind, "source": m.source}
            for m in scoped_query(db, Memory, uid).all()
        ],
        "files": [
            {"id": f.id, "name": f.name, "size_bytes": f.size_bytes,
             "storage_path": f.storage_path, "source": f.source,
             "deleted_at": f.deleted_at.isoformat() if f.deleted_at else None}
            for f in scoped_query(db, File, uid).all()
        ],
        "todos": [
            {"id": t.id, "title": t.title, "done": t.done}
            for t in scoped_query(db, Todo, uid).all()
        ],
        "calendar_events": [
            {"id": e.id, "title": e.title,
             "start_at": e.start_at.isoformat(), "end_at": e.end_at.isoformat()}
            for e in scoped_query(db, CalendarEvent, uid).all()
        ],
        "email_drafts": [
            {"id": d.id, "to": json.loads(d.to_json), "subject": d.subject, "body": d.body}
            for d in scoped_query(db, EmailDraft, uid).all()
        ],
        "schedules": [
            {"id": s.id, "prompt": s.prompt, "schedule_type": s.schedule_type,
             "enabled": s.enabled}
            for s in scoped_query(db, Schedule, uid).all()
        ],
        "notes": [
            {"id": n.id, "title": n.title,
             "content": _read_note_content(n.storage_path)}
            for n in scoped_query(db, Note, uid).all()
        ],
        "usage": [r.model_dump() for r in _usage_rows(db, uid)],
        "connectors": [
            {"type": c.type, "status": c.status,
             "scopes": json.loads(c.scopes_json)}
            for c in scoped_query(db, Connector, uid).all()
        ],
    }
    filename = f"lumen-export-{date.today().isoformat()}.json"
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _read_note_content(storage_path: str) -> str | None:
    try:
        text = Path(storage_path).read_text(encoding="utf-8")
    except OSError:
        return None
    lines = text.splitlines()
    if lines and lines[0].startswith("# "):
        return "\n".join(lines[1:]).lstrip("\n")
    return text


@router.delete("/me")
def delete_me(
    payload: AccountDeleteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete the account and everything it owns.

    The body must carry {"confirm": "<the user's own email>"} —
    anything else is 400. After this call the email can register
    again as a brand-new account; nothing of the old one remains
    (rows, drive files, note files, credentials, schedules, usage).
    """
    if payload.confirm != current_user.email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="confirm must be your account email to delete the account",
        )
    uid = current_user.id
    email = current_user.email

    # refresh token 全部作废：否则删号后 30 天内旧 token 还能换出新 access token
    revocation.forget_all(uid)

    # Physical files first: the user's whole drive + notes trees.
    for root in (settings.drive_root, settings.notes_root):
        user_dir = Path(root) / uid
        if user_dir.exists():
            shutil.rmtree(user_dir)

    # Rows, in dependency order (explicit deletes: SQLite in tests
    # does not enforce FK cascades, and explicit is auditable).
    db.query(Message).filter(Message.user_id == uid).delete()
    db.query(Conversation).filter(Conversation.user_id == uid).delete()
    db.query(TaskStep).filter(TaskStep.user_id == uid).delete()
    db.query(Task).filter(Task.user_id == uid).delete()
    db.query(Approval).filter(Approval.user_id == uid).delete()
    db.query(Credential).filter(Credential.user_id == uid).delete()
    db.query(Connector).filter(Connector.user_id == uid).delete()
    db.query(File).filter(File.user_id == uid).delete()
    db.query(Memory).filter(Memory.user_id == uid).delete()
    db.query(Todo).filter(Todo.user_id == uid).delete()
    db.query(CalendarEvent).filter(CalendarEvent.user_id == uid).delete()
    db.query(UsageRecord).filter(UsageRecord.user_id == uid).delete()
    db.query(EmailDraft).filter(EmailDraft.user_id == uid).delete()
    db.query(Schedule).filter(Schedule.user_id == uid).delete()
    db.query(Note).filter(Note.user_id == uid).delete()
    db.query(AuditLog).filter(AuditLog.user_id == uid).delete()
    db.query(EmailCode).filter(EmailCode.email == email).delete()
    db.delete(current_user)
    db.commit()

    # One traceable row survives, with no PII: the deletion happened.
    db.add(AuditLog(
        user_id=None, actor="system", action="account.delete",
        target_type="user", target_id=None, result="ok",
        detail_json=json.dumps(
            {"email_sha256": hashlib.sha256(email.encode()).hexdigest()},
            ensure_ascii=False,
        ),
    ))
    db.commit()
    return {"deleted": True, "email": email}
