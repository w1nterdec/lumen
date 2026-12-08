"""Task engine — Phase 2 (plan p6/p8).

The seven-state machine, approval gating, idempotent step execution,
checkpoints, retry-from-failed-step, and undo. This module is the
single place where task state changes; the API routes and the worker
both call into it, so a task can never be double-run: run_task only
picks up tasks in ``queued`` (or a failed/suspended task explicitly
resumed), and each step is claimed (pending -> running) in the same
transaction that executes it.

Approval rules (plan p8):
  L0 read-only: execute directly, audit-logged.
  L1 low-risk write: ask first; an "always allow" grant bound to the
    exact (connector, action, target-scope) triple skips asking.
  L2 medium-risk write: ask every time; the card must show the diff.
  L3 high-risk: ask every time + second confirmation; never
    "always allow". (mail.send is not an L3 action here — it is
    forbidden outright at product level; there is no send tool.)
A rejected approval suspends the task (plan p6). A "remember this
rejection" is stored as a visible Memory (kind=approval_deny) so the
same action auto-suspends next time instead of re-asking, with a
trace left on the task.
"""
import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from .config import settings
from .connectors import (
    ConnectorError,
    ConnectorNotConfigured,
    action_spec,
    get_connector,
)
from .queue import enqueue_task
from .models import (
    Approval,
    ApprovalDecision,
    AuditLog,
    Memory,
    RiskLevel,
    StepStatus,
    Task,
    TaskStatus,
    TaskStep,
    _now,
)
from .push import emit_push

# task status -> allowed next statuses (plan p6; anything else is 409)
TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.queued: {TaskStatus.running, TaskStatus.cancelled},
    TaskStatus.running: {TaskStatus.awaiting_approval, TaskStatus.suspended, TaskStatus.done, TaskStatus.failed, TaskStatus.cancelled},
    TaskStatus.awaiting_approval: {TaskStatus.queued, TaskStatus.running, TaskStatus.suspended, TaskStatus.cancelled},
    TaskStatus.suspended: {TaskStatus.queued, TaskStatus.cancelled},
    TaskStatus.failed: {TaskStatus.queued, TaskStatus.cancelled},
    TaskStatus.done: set(),
    TaskStatus.cancelled: set(),
}


class IllegalTransition(Exception):
    pass


def transition_task(db: Session, task: Task, to: TaskStatus) -> Task:
    allowed = TRANSITIONS.get(task.status, set())
    if to not in allowed:
        raise IllegalTransition(f"cannot move task {task.id} from {task.status.value} to {to.value}")
    task.status = to
    task.updated_at = _now()
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def _as_aware(dt: datetime | None) -> datetime | None:
    """SQLite stores datetimes naive; Postgres keeps tz. Normalise so
    comparisons never raise in either backend."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _audit(db: Session, user_id: str, action: str, target_type: str | None, target_id: str | None, result: str, detail: dict | None = None) -> None:
    db.add(AuditLog(user_id=user_id, actor="system", action=action, target_type=target_type, target_id=target_id, result=result,
                    detail_json=json.dumps(detail or {}, ensure_ascii=False)))
    db.commit()


def _load_json(text: str | None) -> dict:
    try:
        return json.loads(text) if text else {}
    except json.JSONDecodeError:
        return {}


def _dump_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def create_task(db: Session, user_id: str, title: str, steps: list[dict], conversation_id: str | None = None) -> Task:
    task = Task(user_id=user_id, conversation_id=conversation_id, title=title, status=TaskStatus.queued)
    db.add(task)
    db.flush()
    for i, s in enumerate(steps):
        db.add(TaskStep(
            task_id=task.id, user_id=user_id, seq=i, kind=s["kind"],
            status=StepStatus.pending,
            input_json=_dump_json({"action": s["action"], "target": s["target"], "params": s.get("params", {}), "summary": s.get("summary", "")}),
            idempotency_key=f"{task.id}:{i}:{uuid.uuid4().hex[:8]}",
        ))
    db.commit()
    db.refresh(task)
    _audit(db, user_id, "task.create", "task", task.id, "ok", {"title": title, "steps": len(steps)})
    return task


# --- approval helpers -------------------------------------------------

def _deny_memory_matches(db: Session, user_id: str, connector_type: str, action: str, target: str) -> bool:
    for m in db.query(Memory).filter(Memory.user_id == user_id, Memory.kind == "approval_deny").all():
        try:
            d = json.loads(m.content)
        except json.JSONDecodeError:
            continue
        if d.get("connector") == connector_type and d.get("action") == action and d.get("target") == target:
            return True
    return False


def _always_grant(db: Session, user_id: str, connector_type: str, action: str, target: str):
    return (
        db.query(Approval)
        .filter(
            Approval.user_id == user_id,
            Approval.decision == ApprovalDecision.approved_always,
            Approval.revoked_at.is_(None),
            Approval.scope_connector == connector_type,
            Approval.scope_action == action,
            Approval.scope_target == target,
        )
        .first()
    )


def _build_card(db: Session, task: Task, step: TaskStep, action: str, target: str, params: dict, risk: str) -> Approval:
    """Build the complete approval card (plan p8). A card missing any
    field must not be shown — this constructor always fills all of them."""
    connector_type, kind, _ = action_spec(action)
    diff = None
    revocable = True
    if action == "drive.create_file":
        diff = {"before": None, "after": f"new file {target} (content from the previous step)"}
        rejection = "文件不会被写入；任务挂起，可稍后恢复或取消。"
    elif action == "calendar.update_event":
        from .connectors import get_connector as _gc

        try:
            cur = _gc(db, task.user_id, "calendar").execute("calendar.freebusy", {"start": "2000-01-01T00:00:00+00:00", "end": "2100-01-01T00:00:00+00:00"}, step.idempotency_key)
            old = next((e for e in cur["events"] if e["id"] == params.get("event_id")), None)
            diff = {"before": old, "after": {k: v for k, v in params.items() if k != "event_id"}}
        except Exception:
            diff = {"before": "current event (could not be read)", "after": params}
        rejection = "日程保持原样；任务挂起，可稍后恢复或取消。"
    elif action == "calendar.create_event":
        diff = {"before": None, "after": params}
        rejection = "日程不会被创建；任务挂起，可稍后恢复或取消。"
    elif action == "drive.trash_file":
        diff = {"before": f"file {target} exists", "after": "moved to recycle bin (restorable for 30 days)"}
        rejection = "文件保留原处；任务挂起，可稍后恢复或取消。"
    elif action == "mail.draft":
        diff = {"before": None, "after": {"to": params.get("to"), "subject": params.get("subject")}}
        rejection = "草稿不会被创建，也不会发送任何邮件；任务挂起，可稍后恢复或取消。"
    elif action == "mail.read" or action == "browser.fetch":
        diff = {"before": None, "after": params}
        rejection = "这一步是只读，不会执行；任务挂起，可稍后恢复或取消。"
    else:
        diff = {"before": None, "after": params}
        rejection = "这一步不会执行；任务挂起，可稍后恢复或取消。"
    if risk == "L3":
        revocable = False
    approval = Approval(
        user_id=task.user_id, task_id=task.id, step_id=step.id,
        action_type=action, target=target,
        risk_level=RiskLevel(risk),
        decision=ApprovalDecision.pending,
        params_json=_dump_json(params),
        diff_json=_dump_json(diff),
        revocable=revocable,
        revoke_window_hours=settings.recycle_retention_days * 24 if action == "drive.trash_file" else 24,
        rejection_effect=rejection,
        scope_connector=connector_type, scope_action=action, scope_target=target,
        requires_second_confirm=(risk == "L3"),
        expires_at=_now() + timedelta(hours=settings.approval_ttl_hours),
    )
    db.add(approval)
    db.commit()
    db.refresh(approval)
    return approval


def _approved_for_step(db: Session, step_id: str) -> Approval | None:
    """A decided approval for this exact step (once or always). The
    engine must recognise it, or approving would just create a fresh
    card and pause again forever."""
    return (
        db.query(Approval)
        .filter(
            Approval.step_id == step_id,
            Approval.decision.in_([ApprovalDecision.approved_once, ApprovalDecision.approved_always]),
            Approval.revoked_at.is_(None),
        )
        .order_by(Approval.decided_at.desc())
        .first()
    )


def _pending_approval(db: Session, step_id: str) -> Approval | None:
    return (
        db.query(Approval)
        .filter(Approval.step_id == step_id, Approval.decision == ApprovalDecision.pending)
        .first()
    )


# --- step execution ---------------------------------------------------

def _step_spec(step: TaskStep) -> dict:
    return _load_json(step.input_json)


def _execute_step(db: Session, task: Task, step: TaskStep) -> dict:
    """Execute one step. Returns the output dict. Raises ConnectorError
    on failure (task -> failed, retry resumes from this step)."""
    spec = _step_spec(step)
    action = spec["action"]
    params = dict(spec.get("params") or {})
    connector_type, kind, risk = action_spec(action)

    # report.generate is internal: assemble notes text from previous
    # steps' outputs, then produce the draft (model when configured,
    # deterministic template otherwise — labelled as such).
    if action == "report.generate":
        notes = []
        prev = (
            db.query(TaskStep)
            .filter(TaskStep.task_id == task.id, TaskStep.seq < step.seq, TaskStep.status == StepStatus.done)
            .order_by(TaskStep.seq.asc())
            .all()
        )
        for p in prev:
            out = _load_json(p.output_json)
            if isinstance(out.get("content"), str):
                notes.append(out["content"])
            elif isinstance(out.get("files"), list):
                notes.append(f"附件：{', '.join(out['files'])}")
        notes_text = "\n\n".join(notes) if notes else params.get("notes_text", "")
        if not notes_text.strip():
            raise ConnectorError("no meeting notes found to summarise — add notes under Notes/ first")
        draft, generator = _generate_report(notes_text, db, task.user_id)
        return {"generated": draft, "generator": generator}

    # Fill drive.create_file content from the previous generate step.
    if action == "drive.create_file" and not params.get("content"):
        prev = (
            db.query(TaskStep)
            .filter(TaskStep.task_id == task.id, TaskStep.seq < step.seq, TaskStep.status == StepStatus.done)
            .order_by(TaskStep.seq.desc())
            .first()
        )
        if prev is not None:
            out = _load_json(prev.output_json)
            if out.get("generated"):
                params["content"] = out["generated"]
        if not params.get("content"):
            raise ConnectorError("nothing to write: no generated content from a previous step")

    connector = get_connector(db, task.user_id, connector_type)
    return connector.execute(action, params, step.idempotency_key)


def _generate_report(notes_text: str, db: Session, user_id: str) -> tuple[str, str]:
    """Draft the report. With a model key configured, the cheap exec
    model writes it (metered as kind="tool"); without one, a
    deterministic template draft is used and labelled generator=
    template so nobody mistakes it for model output."""
    if settings.openrouter_api_key:
        try:
            import asyncio

            from .openrouter import OpenRouterClient
            from .usage import check_daily_cap, record_usage

            # Phase 4: never spend model tokens past the daily cap
            # for a report draft — the template fallback is free.
            check_daily_cap(db, user_id)
            client = OpenRouterClient(
                api_key=settings.openrouter_api_key,
                base_url=settings.openrouter_base_url,
                timeout=settings.openrouter_timeout_seconds,
            )
            text, usage = asyncio.run(client.chat_complete(
                settings.openrouter_exec_model,
                [{"role": "system", "content": "把以下会议纪要整理成一份结构清晰的中文周报（Markdown），保留决议与待办。只输出周报正文。"},
                 {"role": "user", "content": notes_text}],
            ))
            if usage is not None:
                record_usage(db, user_id, settings.openrouter_exec_model, "tool", usage)
            if text.strip():
                return text, "model"
        except Exception:
            pass  # model failed: fall through to the template draft
    return _generate_report_text(notes_text), "template"


def _generate_report_text(notes_text: str) -> str:
    """Deterministic template draft (used when no model key is set).
    The output is labelled generator=template so nobody mistakes it
    for model output; with a key, Phase 1's chat path is the model
    route and this function is not used for generation."""
    lines = [ln.strip() for ln in notes_text.splitlines() if ln.strip()]
    body = "\n".join(f"- {ln}" for ln in lines)
    return f"# 周报\n\n## 本周纪要要点\n\n{body}\n\n（草稿由模板生成，未接模型时使用；接通 OpenRouter 后由模型生成。）\n"


def run_task(db: Session, task_id: str) -> Task:
    """Run a task to completion, approval-pause, failure or cancel.
    Safe to call twice: only queued/running tasks are picked up, and
    done steps are never re-executed (idempotency keys + status)."""
    task = db.query(Task).filter(Task.id == task_id).first()
    if task is None:
        raise ValueError(f"task not found: {task_id}")
    if task.status in (TaskStatus.done, TaskStatus.cancelled):
        return task
    if task.status == TaskStatus.awaiting_approval:
        return task  # waiting on a human; resume() handles the restart
    if task.status in (TaskStatus.suspended, TaskStatus.failed):
        raise IllegalTransition(f"task {task.id} is {task.status.value}; resume it first")
    if task.status == TaskStatus.queued:
        # 原子认领：check-then-act 会让两个执行者（API 同步跑 + worker /
        # 双击 approve / run-now 与轮询）都通过检查，导致同一任务双跑、
        # 读步骤重复执行、token 重复计费。只有真正把状态从 queued 改成
        # running 的那一方继续，rowcount==0 说明已被别人抢走。
        claimed = (
            db.query(Task)
            .filter(Task.id == task.id, Task.status == TaskStatus.queued)
            .update({Task.status: TaskStatus.running}, synchronize_session=False)
        )
        db.commit()
        db.refresh(task)
        if claimed == 0:
            return task

    steps = (
        db.query(TaskStep)
        .filter(TaskStep.task_id == task.id)
        .order_by(TaskStep.seq.asc())
        .all()
    )
    for step in steps:
        if step.status == StepStatus.done:
            continue  # checkpoint: never re-execute a completed step
        if step.status == StepStatus.skipped:
            continue
        spec = _step_spec(step)
        action = spec["action"]
        params = dict(spec.get("params") or {})
        connector_type, kind, risk = action_spec(action)

        # Approval gate for write steps.
        if kind == "write":
            if _deny_memory_matches(db, task.user_id, connector_type, action, spec["target"]):
                step.status = StepStatus.skipped
                step.checkpoint_json = _dump_json({"skipped_reason": "user previously rejected this action (remembered)"})
                db.commit()
                transition_task(db, task, TaskStatus.suspended)
                _audit(db, task.user_id, "task.suspended", "task", task.id, "ok", {"reason": "remembered rejection", "action": action})
                return task
            grant = _always_grant(db, task.user_id, connector_type, action, spec["target"])
            existing = _pending_approval(db, step.id)
            decided = _approved_for_step(db, step.id)
            if grant is None and decided is None and existing is None:
                _build_card(db, task, step, action, spec["target"], params, risk)
                transition_task(db, task, TaskStatus.awaiting_approval)
                emit_push(db, task.user_id, "approval.pending", {"task_id": task.id, "step_id": step.id, "action": action, "target": spec["target"]})
                return task
            if existing is not None:
                transition_task(db, task, TaskStatus.awaiting_approval)
                return task

        # Execute the step.
        step.status = StepStatus.running
        db.commit()
        try:
            output = _execute_step(db, task, step)
        except (ConnectorError, ConnectorNotConfigured) as exc:
            step.status = StepStatus.failed
            step.checkpoint_json = _dump_json({"error": str(exc), "failed_at": _now().isoformat()})
            db.commit()
            transition_task(db, task, TaskStatus.failed)
            _audit(db, task.user_id, "task.failed", "task", task.id, "failed", {"step_id": step.id, "error": str(exc)})
            emit_push(db, task.user_id, "task.failed", {"task_id": task.id, "step_id": step.id, "error": str(exc)})
            return task
        step.status = StepStatus.done
        step.output_json = _dump_json(output)
        step.checkpoint_json = _dump_json({"completed_at": _now().isoformat()})
        db.commit()

    transition_task(db, task, TaskStatus.done)
    _audit(db, task.user_id, "task.done", "task", task.id, "ok", {"title": task.title})
    emit_push(db, task.user_id, "task.done", {"task_id": task.id, "title": task.title})
    return task


def resume_task(db: Session, task: Task) -> Task:
    """Resume a suspended/failed task: reset its failed step to pending
    (done steps keep their checkpoints) and re-run from there."""
    if task.status == TaskStatus.suspended:
        for step in db.query(TaskStep).filter(TaskStep.task_id == task.id, TaskStep.status == StepStatus.skipped).all():
            step.status = StepStatus.pending
            step.checkpoint_json = None
            db.commit()
        transition_task(db, task, TaskStatus.queued)
    elif task.status == TaskStatus.failed:
        for step in db.query(TaskStep).filter(TaskStep.task_id == task.id, TaskStep.status == StepStatus.failed).all():
            step.status = StepStatus.pending
            step.checkpoint_json = None
            db.commit()
        transition_task(db, task, TaskStatus.queued)
    elif task.status == TaskStatus.awaiting_approval:
        transition_task(db, task, TaskStatus.queued)
    else:
        raise IllegalTransition(f"cannot resume task in state {task.status.value}")
    return run_task(db, task.id)


def decide_approval(db: Session, approval: Approval, user_id: str, approve: bool, scope: str = "once", second_confirm: bool = False, remember_reject: bool = False) -> Approval:
    """Approve or reject a pending card. Returns the updated approval."""
    if approval.decision != ApprovalDecision.pending:
        raise IllegalTransition(f"approval {approval.id} already decided: {approval.decision.value}")
    if approval.expires_at and _as_aware(approval.expires_at) < _now():
        task = db.query(Task).filter(Task.id == approval.task_id).first() if approval.task_id else None
        if task is not None and task.status == TaskStatus.awaiting_approval:
            transition_task(db, task, TaskStatus.cancelled)
        raise IllegalTransition("approval expired; the task was cancelled")
    if approval.risk_level == RiskLevel.l3 and approve and approval.requires_second_confirm and not second_confirm:
        raise IllegalTransition("L3 actions need a second confirmation (second_confirm=true)")
    if approve and scope == "always":
        if approval.risk_level == RiskLevel.l3:
            raise IllegalTransition("L3 actions can never be 'always allow'")
        approval.decision = ApprovalDecision.approved_always
    elif approve:
        approval.decision = ApprovalDecision.approved_once
    else:
        approval.decision = ApprovalDecision.rejected
    approval.decided_by = user_id
    approval.decided_at = _now()
    approval.second_confirmed = bool(second_confirm)
    db.commit()
    _audit(db, user_id, "approval.approved" if approve else "approval.rejected", "approval", approval.id, "ok",
           {"action": approval.action_type, "target": approval.target, "scope": scope})

    task = db.query(Task).filter(Task.id == approval.task_id).first() if approval.task_id else None
    if task is None:
        return approval
    if approve:
        if task.status == TaskStatus.awaiting_approval:
            transition_task(db, task, TaskStatus.queued)
            # 不同步执行：批准后的步骤可能包含模型调用，同步跑会让这个
            # HTTP 请求挂几十秒甚至超时，前端表现为「点了批准没反应」。
            # 交给 worker；Redis 不可用时才退回进程内执行（queue 有断路器）。
            if not enqueue_task(task.id):
                run_task(db, task.id)
    else:
        if remember_reject:
            db.add(Memory(user_id=user_id, content=_dump_json({
                "connector": approval.scope_connector, "action": approval.action_type, "target": approval.scope_target,
            }), kind="approval_deny", source="approval_reject_remember"))
            db.commit()
        step = db.query(TaskStep).filter(TaskStep.id == approval.step_id).first() if approval.step_id else None
        if step is not None:
            step.status = StepStatus.skipped
            step.checkpoint_json = _dump_json({"skipped_reason": "approval rejected by user"})
            db.commit()
        if task.status == TaskStatus.awaiting_approval:
            transition_task(db, task, TaskStatus.suspended)
    return approval


def undo_step(db: Session, task: Task, step: TaskStep) -> dict:
    """Undo a completed write step (plan p8: undo must be real)."""
    if step.status != StepStatus.done:
        raise IllegalTransition(f"only a done step can be undone (step is {step.status.value})")
    spec = _step_spec(step)
    action = spec["action"]
    output = _load_json(step.output_json)
    connector_type, kind, risk = action_spec(action)
    connector = get_connector(db, task.user_id, connector_type)
    if action == "drive.create_file":
        result = connector.execute("drive.trash_file", {"file_id": output["file_id"]}, step.idempotency_key + ":undo")
        undone = bool(result.get("trashed") or result.get("already_trashed"))
    elif action == "calendar.create_event":
        result = connector.execute("calendar.delete_event", {"event_id": output["event_id"]}, step.idempotency_key + ":undo")
        undone = bool(result.get("deleted"))
    elif action == "calendar.update_event":
        from .models import CalendarEvent

        row = db.query(CalendarEvent).filter(CalendarEvent.user_id == task.user_id, CalendarEvent.id == output["event_id"]).first()
        if row is None or not row.snapshot_json:
            raise ConnectorError("cannot undo: no snapshot of the previous values")
        snap = json.loads(row.snapshot_json)
        row.title, row.description = snap["title"], snap["description"]
        row.start_at = datetime.fromisoformat(snap["start_at"])
        row.end_at = datetime.fromisoformat(snap["end_at"])
        db.commit()
        undone = True
    elif action == "todo.create":
        from .models import Todo

        row = db.query(Todo).filter(Todo.user_id == task.user_id, Todo.id == output["todo_id"]).first()
        if row is not None:
            db.delete(row)
            db.commit()
        undone = True
    else:
        raise IllegalTransition(f"step {action} is not undoable (read-only or internal step)")
    step.checkpoint_json = _dump_json({"undone_at": _now().isoformat(), "undone": undone})
    db.commit()
    _audit(db, task.user_id, "task_step.undo", "task_step", step.id, "ok", {"action": action})
    return {"undone": undone, "action": action}
