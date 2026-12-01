"""Memory routes — Phase 3 (plan p7/p11).

Long-term memory is user-visible, user-editable and user-deletable:
every memory the agent could ever use shows up here, including
Phase 2's ``approval_deny`` control records (kind=approval_deny —
they are listed so the user can see and delete them, but they
cannot be created or edited through this API; only preference/fact
memories can).

Auto-save policy: the agent does NOT silently write memories from
chat in Phase 3. Memories are created by the user here, or by an
explicit product flow (approval "remember rejection") that is
itself visible in this list.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..models import Memory, User, _now
from ..schemas import MemoryCreateRequest, MemoryResponse, MemoryUpdateRequest

router = APIRouter(prefix="/memories", tags=["memories"])


def _out(m: Memory) -> MemoryResponse:
    return MemoryResponse(
        id=m.id, content=m.content, kind=m.kind, source=m.source,
        visible=m.visible, created_at=m.created_at.isoformat(),
        updated_at=m.updated_at.isoformat(),
    )


@router.get("", response_model=list[MemoryResponse])
def list_memories(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = scoped_query(db, Memory, current_user.id).order_by(Memory.created_at.desc()).all()
    return [_out(m) for m in rows]


@router.post("", response_model=MemoryResponse, status_code=status.HTTP_201_CREATED)
def create_memory(payload: MemoryCreateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = Memory(
        user_id=current_user.id, content=payload.content,
        kind=payload.kind, source=payload.source or "user",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.patch("/{memory_id}", response_model=MemoryResponse)
def update_memory(memory_id: str, payload: MemoryUpdateRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = scoped_query(db, Memory, current_user.id).filter(Memory.id == memory_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="memory not found")
    if row.kind == "approval_deny":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="approval_deny records cannot be edited (delete them instead)")
    if payload.content is not None:
        row.content = payload.content
    if payload.kind is not None:
        row.kind = payload.kind
    row.updated_at = _now()
    db.commit()
    db.refresh(row)
    return _out(row)


@router.delete("/{memory_id}", response_model=MemoryResponse)
def delete_memory(memory_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = scoped_query(db, Memory, current_user.id).filter(Memory.id == memory_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="memory not found")
    out = _out(row)
    db.delete(row)
    db.commit()
    return out
