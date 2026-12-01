"""Drive file routes — Phase 2 (plan p7/p8).

Direct user actions (the user explicitly uploading / restoring /
trashing a file in the UI) — the approval flow applies to
agent-initiated writes, not to the user acting directly. Trash is a
soft delete with a 30-day recycle window; restore brings it back.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..connectors import ConnectorNotConfigured, get_connector
from ..database import get_db
from ..deps import get_current_user, scoped_query
from ..models import File, User
from ..schemas import CreateFileRequest, FileResponse

router = APIRouter(prefix="/drive", tags=["drive"])


def _out(f: File) -> FileResponse:
    return FileResponse(
        id=f.id, name=f.name, size_bytes=f.size_bytes, storage_path=f.storage_path,
        source=f.source, deleted_at=f.deleted_at.isoformat() if f.deleted_at else None,
        created_at=f.created_at.isoformat(),
    )


@router.get("/files", response_model=list[FileResponse])
def list_files(include_deleted: bool = False, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = scoped_query(db, File, current_user.id)
    if not include_deleted:
        q = q.filter(File.deleted_at.is_(None))
    return [_out(f) for f in q.order_by(File.created_at.desc()).all()]


@router.post("/files", response_model=FileResponse, status_code=status.HTTP_201_CREATED)
def create_file(payload: CreateFileRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    import uuid

    try:
        conn = get_connector(db, current_user.id, "drive")
        out = conn.execute("drive.create_file", {"path": payload.path, "content": payload.content, "source": payload.source}, f"upload:{uuid.uuid4().hex}")
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    row = db.query(File).filter(File.id == out["file_id"]).first()
    return _out(row)


@router.get("/files/{file_id}", response_model=FileResponse)
def get_file(file_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = scoped_query(db, File, current_user.id).filter(File.id == file_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file not found")
    return _out(row)


@router.get("/files/{file_id}/content")
def get_file_content(file_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = scoped_query(db, File, current_user.id).filter(File.id == file_id).first()
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file not found")
    try:
        conn = get_connector(db, current_user.id, "drive")
        out = conn.execute("drive.read_file", {"path": row.name}, f"read:{file_id}")
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    return {"id": row.id, "name": row.name, "content": out["content"]}


@router.post("/files/{file_id}/restore", response_model=FileResponse)
def restore_file(file_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        conn = get_connector(db, current_user.id, "drive")
        conn.execute("drive.restore_file", {"file_id": file_id}, f"restore:{file_id}")
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    row = scoped_query(db, File, current_user.id).filter(File.id == file_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file not found")
    return _out(row)


@router.delete("/files/{file_id}", response_model=FileResponse)
def trash_file(file_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        conn = get_connector(db, current_user.id, "drive")
        conn.execute("drive.trash_file", {"file_id": file_id}, f"trash:{file_id}")
    except ConnectorNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    row = scoped_query(db, File, current_user.id).filter(File.id == file_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file not found")
    return _out(row)
