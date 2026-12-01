"""Task routes — Phase 2 (plan p6/p11).

POST /tasks plans a prompt into a real task (planner.py) and starts
it; the engine runs read-only steps immediately and pauses at the
first write step that needs approval. pause / resume / cancel /
retry follow the seven-state machine in engine.py — illegal
transitions are 409, never silently accepted.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..engine import (
    IllegalTransition,
    create_task,
    resume_task,
    run_task,
    transition_task,
    undo_step,
    _load_json,
)
from ..models import Task, TaskStatus, TaskStep, User
from ..openrouter import get_openrouter_client
from ..planner import PlannerError, plan_task
from ..queue import enqueue_task
from ..usage import UsageCapExceeded
from ..schemas import (
    CreateTaskRequest,
    TaskDetailResponse,
    TaskResponse,
    TaskStepResponse,
)

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _step_out(step: TaskStep) -> TaskStepResponse:
    spec = _load_json(step.input_json)
    out = _load_json(step.output_json)
    err = _load_json(step.checkpoint_json).get("error")
    undone = bool(_load_json(step.checkpoint_json).get("undone"))
    return TaskStepResponse(
        id=step.id, seq=step.seq, kind=step.kind, status=step.status.value,
        action=spec.get("action"), target=spec.get("target"), summary=spec.get("summary"),
        output=out or None, error=err, undone=undone,
    )


def _task_out(task: Task) -> TaskResponse:
    return TaskResponse(
        id=task.id, title=task.title, status=task.status.value,
        conversation_id=task.conversation_id,
        created_at=task.created_at.isoformat(), updated_at=task.updated_at.isoformat(),
    )


def _detail_out(db: Session, task: Task) -> TaskDetailResponse:
    steps = (
        db.query(TaskStep).filter(TaskStep.task_id == task.id)
        .order_by(TaskStep.seq.asc()).all()
    )
    base = _task_out(task)
    return TaskDetailResponse(**base.model_dump(), steps=[_step_out(s) for s in steps])


def _task_or_404(db: Session, task_id: str, user: User) -> Task:
    task = scoped_query(db, Task, user.id).filter(Task.id == task_id).first()
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="task not found")
    return task


def _schedule_run(db: Session, task: Task) -> None:
    """Hand the task to the worker via Redis; if Redis is down, run it
    synchronously in-process (documented fallback). Either way the
    engine — not the queue — owns the state."""
    if not enqueue_task(task.id):
        run_task(db, task.id)


@router.post("", response_model=TaskDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_task_endpoint(
    payload: CreateTaskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    client=Depends(get_openrouter_client),
):
    try:
        title, steps = await plan_task(db, current_user, payload.prompt, client)
    except UsageCapExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        )
    except PlannerError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        )
    task = create_task(db, current_user.id, payload.title or title, steps, payload.conversation_id)
    _schedule_run(db, task)
    db.refresh(task)
    return _detail_out(db, task)


@router.get("", response_model=list[TaskResponse])
def list_tasks(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Light list: no steps (a task detail call carries those).

    Keeping steps out of the list is what makes it one cheap indexed
    query — the frontend fetches /tasks/{id} when a card is expanded.
    """
    tasks = (
        scoped_query(db, Task, current_user.id)
        .order_by(Task.created_at.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    return [_task_out(t) for t in tasks]


@router.get("/{task_id}", response_model=TaskDetailResponse)
def get_task(task_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _detail_out(db, _task_or_404(db, task_id, current_user))


@router.post("/{task_id}/pause", response_model=TaskDetailResponse)
def pause_task(task_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    task = _task_or_404(db, task_id, current_user)
    try:
        if task.status == TaskStatus.running:
            transition_task(db, task, TaskStatus.suspended)
        elif task.status == TaskStatus.queued:
            transition_task(db, task, TaskStatus.suspended)
        else:
            raise IllegalTransition(f"cannot pause task in state {task.status.value}")
    except IllegalTransition as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return _detail_out(db, task)


@router.post("/{task_id}/resume", response_model=TaskDetailResponse)
def resume_task_endpoint(task_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    task = _task_or_404(db, task_id, current_user)
    try:
        task = resume_task(db, task)
    except IllegalTransition as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return _detail_out(db, task)


@router.post("/{task_id}/cancel", response_model=TaskDetailResponse)
def cancel_task(task_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    task = _task_or_404(db, task_id, current_user)
    try:
        transition_task(db, task, TaskStatus.cancelled)
    except IllegalTransition as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return _detail_out(db, task)


@router.post("/{task_id}/retry", response_model=TaskDetailResponse)
def retry_task(task_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Re-run from the failed step — done steps keep their checkpoints
    and are never re-executed (idempotency, plan p6)."""
    task = _task_or_404(db, task_id, current_user)
    try:
        task = resume_task(db, task)
    except IllegalTransition as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return _detail_out(db, task)


@router.post("/{task_id}/steps/{step_id}/undo", response_model=TaskDetailResponse)
def undo_step_endpoint(task_id: str, step_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    task = _task_or_404(db, task_id, current_user)
    step = (
        db.query(TaskStep)
        .filter(TaskStep.id == step_id, TaskStep.task_id == task.id, TaskStep.user_id == current_user.id)
        .first()
    )
    if step is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="step not found")
    try:
        undo_step(db, task, step)
    except IllegalTransition as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return _detail_out(db, task)
