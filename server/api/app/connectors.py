"""Connector layer — Phase 2 live implementation (plan p9).

Every connector implements the Phase 0 interface (authorize /
status / tools / revoke) plus ``execute`` — the single entry point
the task engine calls. The Agent/engine only talks to connectors
through this interface, so adding a seventh connector never touches
the orchestration layer.

Providers shipped in Phase 2 (all real, persisted, no fake data):
  - calendar: ``local`` — events in the calendar_events table.
    ``caldav`` is a declared interface that answers 503 until a real
    CalDAV provider is configured AND implemented.
  - drive: ``local`` — files on disk under DRIVE_ROOT + rows in the
    files table (trash = soft delete). ``s3`` is a declared interface.
  - todo: Lumen-owned todos in the todos table (plan p9 fallback).
  - mail: real IMAP read + draft-only (Phase 3). No send tool exists.
  - browser: server-side fetch + text extraction, public pages only
    (Phase 3).
  - notes: local markdown store (Phase 4). One .md file per note
    under NOTES_ROOT/<user_id>/; the notes table is the index.
    Authorisation lapses after notes_default_expiry_days (or the
    expires_in_seconds given at connect) — the connector then
    reports "expired" and a reconnect (same connect endpoint, one
    click) renews it. That is the prototype's "授权已过期" state,
    made real: expired is a real status, not a label.

Tokens: local providers need no OAuth token, so no credential rows
are created for them. A provider that does need a token stores it
encrypted in the credentials table (crypto.py) and revoke() deletes
it server-side + writes an audit log.
"""
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import Session

from .config import settings
from .crypto import encrypt_token
from .models import AuditLog, CalendarEvent, Connector as ConnectorRow, Credential, File, Todo, _now


class ConnectorNotConfigured(Exception):
    """The connector type/provider is not set up — never fake a result."""


class ConnectorError(Exception):
    """A real provider call failed (validation, missing file, ...)."""


@dataclass
class ToolSpec:
    name: str
    kind: str  # "read" | "write"
    risk_level: str  # L0 | L1 | L2 | L3


# Action -> (connector type, kind, risk). The planner and the engine
# both validate against this table; an action not listed here can
# never be executed. mail.send is deliberately absent (L3, disabled).
ACTION_TABLE: dict[str, tuple[str, str, str]] = {
    "drive.list_files": ("drive", "read", "L0"),
    "drive.read_file": ("drive", "read", "L0"),
    "drive.create_file": ("drive", "write", "L1"),
    "drive.trash_file": ("drive", "write", "L2"),
    "drive.restore_file": ("drive", "write", "L1"),
    "calendar.freebusy": ("calendar", "read", "L0"),
    "calendar.create_event": ("calendar", "write", "L1"),
    "calendar.update_event": ("calendar", "write", "L2"),
    "calendar.delete_event": ("calendar", "write", "L2"),
    "todo.list": ("todo", "read", "L0"),
    "todo.create": ("todo", "write", "L1"),
    "todo.complete": ("todo", "write", "L1"),
    "report.generate": ("drive", "read", "L0"),  # internal compute, no external write
    # Phase 3: mail is draft-only (mail.send does not exist anywhere);
    # browser is read-only text extraction.
    "mail.read": ("mail", "read", "L0"),
    "mail.draft": ("mail", "write", "L1"),
    "browser.fetch": ("browser", "read", "L0"),
    # Phase 4: notes — local markdown store, read + write.
    "notes.list": ("notes", "read", "L0"),
    "notes.read": ("notes", "read", "L0"),
    "notes.create": ("notes", "write", "L1"),
    "notes.update": ("notes", "write", "L2"),
    "notes.delete": ("notes", "write", "L2"),
}

FORBIDDEN_ACTIONS = {"mail.send", "mail.delete", "payment.charge", "file.delete_permanent"}


def action_spec(action: str) -> tuple[str, str, str]:
    if action in FORBIDDEN_ACTIONS:
        raise ConnectorError(f"action {action} is forbidden by product policy")
    spec = ACTION_TABLE.get(action)
    if spec is None:
        raise ConnectorError(f"unknown action {action}")
    return spec


class Connector(ABC):
    type: str = ""

    def __init__(self, db: Session, user_id: str):
        self.db = db
        self.user_id = user_id

    @abstractmethod
    def authorize(self, config: dict | None = None) -> dict:
        """Start the auth flow. Returns connection info (no tokens)."""
        raise NotImplementedError

    @abstractmethod
    def status(self) -> dict:
        raise NotImplementedError

    @abstractmethod
    def tools(self) -> list[ToolSpec]:
        raise NotImplementedError

    @abstractmethod
    def revoke(self) -> None:
        """Delete stored tokens + platform revoke + audit log."""
        raise NotImplementedError

    @abstractmethod
    def execute(self, action: str, params: dict, idempotency_key: str) -> dict:
        """Run one tool action. Must be idempotent on idempotency_key."""
        raise NotImplementedError

    # -- shared helpers -------------------------------------------------
    def _row(self) -> ConnectorRow | None:
        return (
            self.db.query(ConnectorRow)
            .filter(ConnectorRow.user_id == self.user_id, ConnectorRow.type == self.type)
            .first()
        )

    def _require_connected(self) -> ConnectorRow:
        row = self._row()
        if row is None or row.status != "connected":
            raise ConnectorNotConfigured(f"connector {self.type} is not connected")
        return row

    def _store_credential(self, connector_row: ConnectorRow, access_token: str, refresh_token: str | None = None) -> None:
        cred = (
            self.db.query(Credential)
            .filter(Credential.connector_id == connector_row.id)
            .first()
        )
        if cred is None:
            cred = Credential(connector_id=connector_row.id, user_id=self.user_id)
            self.db.add(cred)
        cred.encrypted_access_token = encrypt_token(access_token)
        cred.encrypted_refresh_token = encrypt_token(refresh_token) if refresh_token else None
        self.db.commit()

    def _delete_credentials(self, connector_row: ConnectorRow) -> None:
        self.db.query(Credential).filter(Credential.connector_id == connector_row.id).delete()
        self.db.commit()

    def _audit(self, action: str, result: str, detail: dict | None = None) -> None:
        self.db.add(AuditLog(
            user_id=self.user_id, actor=f"user:{self.user_id}", action=action,
            target_type="connector", target_id=self.type, result=result,
            detail_json=json.dumps(detail or {}, ensure_ascii=False),
        ))
        self.db.commit()


def _user_bytes_used(db: Session, user_id: str) -> int:
    """用户 drive 已占用字节数（含已进回收站、尚未被 GC 物理删除的文件）。"""
    total = (
        db.query(func.coalesce(func.sum(File.size_bytes), 0))
        .filter(File.user_id == user_id)
        .scalar()
    )
    return int(total or 0)


def _safe_rel_path(path: str) -> str:
    """Reject absolute paths and '..' — the model must never choose a
    target outside the user's own drive root (plan p10)."""
    clean = path.strip().lstrip("/")
    parts = [p for p in clean.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ConnectorError(f"unsafe drive path: {path!r}")
    if not parts:
        raise ConnectorError("empty drive path")
    return "/".join(parts)


class LocalDriveConnector(Connector):
    type = "drive"

    def __init__(self, db: Session, user_id: str):
        super().__init__(db, user_id)
        self.root = Path(settings.drive_root) / user_id

    def authorize(self, config: dict | None = None) -> dict:
        row = self._row()
        if row is None:
            row = ConnectorRow(user_id=self.user_id, type=self.type, scopes_json=json.dumps(["read", "write"]), status="connected")
            self.db.add(row)
        else:
            row.status = "connected"
        self.db.commit()
        self._audit("connector.connect", "ok", {"type": self.type, "provider": "local"})
        return {"type": self.type, "provider": "local", "status": "connected"}

    def status(self) -> dict:
        row = self._row()
        return {
            "type": self.type, "provider": "local",
            "status": row.status if row else "disconnected",
            "scopes": json.loads(row.scopes_json) if row else [],
            "expires_at": row.expires_at.isoformat() if row and row.expires_at else None,
        }

    def tools(self) -> list[ToolSpec]:
        return [ToolSpec(name=a, kind=k, risk_level=r) for a, (_, k, r) in ACTION_TABLE.items() if _[0] == "drive"]

    def revoke(self) -> None:
        row = self._row()
        if row is not None:
            self._delete_credentials(row)
            row.status = "disconnected"
            self.db.commit()
        self._audit("connector.revoke", "ok", {"type": self.type})

    def _physical(self, rel: str) -> Path:
        return self.root / rel

    def execute(self, action: str, params: dict, idempotency_key: str) -> dict:
        self._require_connected()
        if action == "drive.list_files":
            prefix = _safe_rel_path(params.get("prefix", "")) if params.get("prefix") else ""
            rows = (
                self.db.query(File)
                .filter(File.user_id == self.user_id, File.deleted_at.is_(None))
                .all()
            )
            names = [r.name for r in rows if not prefix or r.name.startswith(prefix)]
            return {"files": names}
        if action == "drive.read_file":
            rel = _safe_rel_path(params["path"])
            row = (
                self.db.query(File)
                .filter(File.user_id == self.user_id, File.name == rel, File.deleted_at.is_(None))
                .first()
            )
            if row is None:
                raise ConnectorError(f"file not found: {rel}")
            physical = self._physical(rel)
            if not physical.exists():
                raise ConnectorError(f"file missing on disk: {rel}")
            return {"path": rel, "content": physical.read_text(encoding="utf-8"), "size_bytes": row.size_bytes}
        if action == "drive.create_file":
            rel = _safe_rel_path(params["path"])
            content = params.get("content", "")
            # Idempotency: same key + user already created this file.
            existing = (
                self.db.query(File)
                .filter(File.user_id == self.user_id, File.idempotency_key == idempotency_key)
                .first()
            )
            if existing is not None:
                return {"path": existing.name, "file_id": existing.id, "deduped": True}
            # 配额：单文件上限 + 每用户总量。回收站里的文件仍占磁盘，
            # 所以这里统计所有行（含已 trash 未 GC 的），避免「删了还在写」。
            size = len(content.encode("utf-8"))
            if size > settings.max_file_bytes:
                raise ConnectorError(
                    f"file too large: {size} bytes > max_file_bytes {settings.max_file_bytes}"
                )
            used = _user_bytes_used(self.db, self.user_id)
            if used + size > settings.drive_user_quota_bytes:
                raise ConnectorError(
                    f"drive quota exceeded: {used + size} > {settings.drive_user_quota_bytes}"
                )
            physical = self._physical(rel)
            physical.parent.mkdir(parents=True, exist_ok=True)
            physical.write_text(content, encoding="utf-8")
            row = File(
                user_id=self.user_id, name=rel, size_bytes=len(content.encode("utf-8")),
                storage_path=str(physical), source=params.get("source", "task"),
                idempotency_key=idempotency_key,
            )
            self.db.add(row)
            self.db.commit()
            self.db.refresh(row)
            return {"path": rel, "file_id": row.id, "deduped": False, "size_bytes": row.size_bytes}
        if action == "drive.trash_file":
            row = self.db.query(File).filter(File.user_id == self.user_id, File.id == params["file_id"]).first()
            if row is None:
                raise ConnectorError(f"file not found: {params['file_id']}")
            if row.deleted_at is not None:
                return {"file_id": row.id, "already_trashed": True}
            from datetime import timedelta

            row.deleted_at = _now()
            row.recycle_expires_at = _now() + timedelta(days=settings.recycle_retention_days)
            self.db.commit()
            return {"file_id": row.id, "trashed": True}
        if action == "drive.restore_file":
            row = self.db.query(File).filter(File.user_id == self.user_id, File.id == params["file_id"]).first()
            if row is None:
                raise ConnectorError(f"file not found: {params['file_id']}")
            row.deleted_at = None
            row.recycle_expires_at = None
            self.db.commit()
            return {"file_id": row.id, "restored": True}
        if action == "report.generate":
            # Internal compute step (no external write). The engine fills
            # params["notes_text"]; here we only validate the input.
            return {"generated": params.get("content", ""), "generator": params.get("generator", "template")}
        raise ConnectorError(f"drive connector cannot execute {action}")


class S3DriveConnector(Connector):
    """Declared S3-compatible drive interface (plan p9). Not implemented
    in Phase 2: without S3 env it answers 503; with env it still
    raises, because no S3 client is wired yet — honest, not faked."""

    type = "drive"

    def authorize(self, config: dict | None = None) -> dict:
        raise ConnectorNotConfigured("S3 drive provider is not implemented in Phase 2 (use local)")

    def status(self) -> dict:
        return {"type": self.type, "provider": "s3", "status": "not_configured", "scopes": [], "expires_at": None}

    def tools(self) -> list[ToolSpec]:
        return [ToolSpec(name=a, kind=k, risk_level=r) for a, (_, k, r) in ACTION_TABLE.items() if _[0] == "drive"]

    def revoke(self) -> None:
        raise ConnectorNotConfigured("S3 drive provider is not implemented in Phase 2")

    def execute(self, action: str, params: dict, idempotency_key: str) -> dict:
        raise ConnectorNotConfigured("S3 drive provider is not implemented in Phase 2")


class LocalCalendarConnector(Connector):
    type = "calendar"

    def authorize(self, config: dict | None = None) -> dict:
        row = self._row()
        if row is None:
            row = ConnectorRow(user_id=self.user_id, type=self.type, scopes_json=json.dumps(["read", "write"]), status="connected")
            self.db.add(row)
        else:
            row.status = "connected"
        self.db.commit()
        self._audit("connector.connect", "ok", {"type": self.type, "provider": "local"})
        return {"type": self.type, "provider": "local", "status": "connected"}

    def status(self) -> dict:
        row = self._row()
        return {
            "type": self.type, "provider": "local",
            "status": row.status if row else "disconnected",
            "scopes": json.loads(row.scopes_json) if row else [],
            "expires_at": row.expires_at.isoformat() if row and row.expires_at else None,
        }

    def tools(self) -> list[ToolSpec]:
        return [ToolSpec(name=a, kind=k, risk_level=r) for a, (_, k, r) in ACTION_TABLE.items() if _[0] == "calendar"]

    def revoke(self) -> None:
        row = self._row()
        if row is not None:
            self._delete_credentials(row)
            row.status = "disconnected"
            self.db.commit()
        self._audit("connector.revoke", "ok", {"type": self.type})

    @staticmethod
    def _parse_dt(value: str) -> datetime:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    def execute(self, action: str, params: dict, idempotency_key: str) -> dict:
        self._require_connected()
        if action == "calendar.freebusy":
            start = self._parse_dt(params["start"])
            end = self._parse_dt(params["end"])
            rows = (
                self.db.query(CalendarEvent)
                .filter(
                    CalendarEvent.user_id == self.user_id,
                    CalendarEvent.deleted_at.is_(None),
                    CalendarEvent.start_at < end,
                    CalendarEvent.end_at > start,
                )
                .order_by(CalendarEvent.start_at.asc())
                .all()
            )
            return {"events": [
                {"id": r.id, "title": r.title, "start_at": r.start_at.isoformat(), "end_at": r.end_at.isoformat()}
                for r in rows
            ]}
        if action == "calendar.create_event":
            existing = (
                self.db.query(CalendarEvent)
                .filter(CalendarEvent.user_id == self.user_id, CalendarEvent.idempotency_key == idempotency_key)
                .first()
            )
            if existing is not None:
                return {"event_id": existing.id, "deduped": True}
            row = CalendarEvent(
                user_id=self.user_id, title=params["title"],
                start_at=self._parse_dt(params["start_at"]), end_at=self._parse_dt(params["end_at"]),
                description=params.get("description"), idempotency_key=idempotency_key,
            )
            self.db.add(row)
            self.db.commit()
            self.db.refresh(row)
            return {"event_id": row.id, "deduped": False}
        if action == "calendar.update_event":
            row = self.db.query(CalendarEvent).filter(CalendarEvent.user_id == self.user_id, CalendarEvent.id == params["event_id"]).first()
            if row is None:
                raise ConnectorError(f"event not found: {params['event_id']}")
            # Snapshot pre-change values FIRST (plan p8 undo rule).
            row.snapshot_json = json.dumps(
                {"title": row.title, "start_at": row.start_at.isoformat(), "end_at": row.end_at.isoformat(), "description": row.description},
                ensure_ascii=False,
            )
            if "title" in params:
                row.title = params["title"]
            if "start_at" in params:
                row.start_at = self._parse_dt(params["start_at"])
            if "end_at" in params:
                row.end_at = self._parse_dt(params["end_at"])
            if "description" in params:
                row.description = params["description"]
            self.db.commit()
            return {"event_id": row.id, "snapshot": json.loads(row.snapshot_json)}
        if action == "calendar.delete_event":
            row = self.db.query(CalendarEvent).filter(CalendarEvent.user_id == self.user_id, CalendarEvent.id == params["event_id"]).first()
            if row is None:
                raise ConnectorError(f"event not found: {params['event_id']}")
            row.snapshot_json = json.dumps(
                {"title": row.title, "start_at": row.start_at.isoformat(), "end_at": row.end_at.isoformat(), "description": row.description},
                ensure_ascii=False,
            )
            row.deleted_at = _now()
            self.db.commit()
            return {"event_id": row.id, "deleted": True}
        raise ConnectorError(f"calendar connector cannot execute {action}")


class CalDAVCalendarConnector(Connector):
    """Declared CalDAV interface (plan p9). Not implemented in Phase 2."""

    type = "calendar"

    def authorize(self, config: dict | None = None) -> dict:
        raise ConnectorNotConfigured("CalDAV provider is not implemented in Phase 2 (use local)")

    def status(self) -> dict:
        return {"type": self.type, "provider": "caldav", "status": "not_configured", "scopes": [], "expires_at": None}

    def tools(self) -> list[ToolSpec]:
        return [ToolSpec(name=a, kind=k, risk_level=r) for a, (_, k, r) in ACTION_TABLE.items() if _[0] == "calendar"]

    def revoke(self) -> None:
        raise ConnectorNotConfigured("CalDAV provider is not implemented in Phase 2")

    def execute(self, action: str, params: dict, idempotency_key: str) -> dict:
        raise ConnectorNotConfigured("CalDAV provider is not implemented in Phase 2")


class LumenTodoConnector(Connector):
    type = "todo"

    def authorize(self, config: dict | None = None) -> dict:
        row = self._row()
        if row is None:
            row = ConnectorRow(user_id=self.user_id, type=self.type, scopes_json=json.dumps(["read", "write"]), status="connected")
            self.db.add(row)
        else:
            row.status = "connected"
        self.db.commit()
        self._audit("connector.connect", "ok", {"type": self.type, "provider": "lumen"})
        return {"type": self.type, "provider": "lumen", "status": "connected"}

    def status(self) -> dict:
        row = self._row()
        return {
            "type": self.type, "provider": "lumen",
            "status": row.status if row else "disconnected",
            "scopes": json.loads(row.scopes_json) if row else [],
            "expires_at": row.expires_at.isoformat() if row and row.expires_at else None,
        }

    def tools(self) -> list[ToolSpec]:
        return [ToolSpec(name=a, kind=k, risk_level=r) for a, (_, k, r) in ACTION_TABLE.items() if _[0] == "todo"]

    def revoke(self) -> None:
        row = self._row()
        if row is not None:
            self._delete_credentials(row)
            row.status = "disconnected"
            self.db.commit()
        self._audit("connector.revoke", "ok", {"type": self.type})

    def execute(self, action: str, params: dict, idempotency_key: str) -> dict:
        self._require_connected()
        if action == "todo.list":
            rows = (
                self.db.query(Todo)
                .filter(Todo.user_id == self.user_id)
                .order_by(Todo.created_at.asc())
                .all()
            )
            return {"todos": [{"id": r.id, "title": r.title, "done": r.done, "due_at": r.due_at.isoformat() if r.due_at else None} for r in rows]}
        if action == "todo.create":
            row = Todo(user_id=self.user_id, title=params["title"], source=params.get("source", "task"))
            self.db.add(row)
            self.db.commit()
            self.db.refresh(row)
            return {"todo_id": row.id}
        if action == "todo.complete":
            row = self.db.query(Todo).filter(Todo.user_id == self.user_id, Todo.id == params["todo_id"]).first()
            if row is None:
                raise ConnectorError(f"todo not found: {params['todo_id']}")
            row.done = True
            self.db.commit()
            return {"todo_id": row.id, "done": True}
        raise ConnectorError(f"todo connector cannot execute {action}")


# All six prototype connector types (plan p9). All six are now
# implemented: calendar/drive/todo (Phase 2), mail/browser (Phase 3),
# notes (Phase 4).
ALL_CONNECTOR_TYPES = ["calendar", "drive", "mail", "todo", "browser", "notes"]
IMPLEMENTED_TYPES = {"calendar", "drive", "todo", "mail", "browser", "notes"}


class ImapMailConnector(Connector):
    """Mail via real IMAP (Phase 3, plan p9). Draft only, never send:
    ``mail.send`` does not exist in ACTION_TABLE and there is no
    execute branch for it — a plan asking to send is rejected by the
    planner before it ever reaches here.

    connect() takes config {imap_host, imap_port, imap_user,
    imap_password, use_ssl, folder}: the password is stored
    Fernet-encrypted in the credentials table; host/user live on the
    connector row's config_json. Gmail works with an app password.
    """

    type = "mail"

    def authorize(self, config: dict | None = None) -> dict:
        config = config or {}
        host = str(config.get("imap_host") or "").strip()
        user = str(config.get("imap_user") or "").strip()
        password = str(config.get("imap_password") or "")
        if not host or not user or not password:
            raise ConnectorNotConfigured(
                "mail connector needs imap_host, imap_user and imap_password "
                "(Gmail: create an app password; any IMAP server works)"
            )
        row = self._row()
        if row is None:
            row = ConnectorRow(user_id=self.user_id, type=self.type, scopes_json=json.dumps(["read", "draft"]), status="connected")
            self.db.add(row)
        else:
            row.status = "connected"
            row.scopes_json = json.dumps(["read", "draft"])
        row.config_json = json.dumps({
            "provider": "imap",
            "imap_host": host,
            "imap_port": int(config.get("imap_port") or 993),
            "imap_user": user,
            "use_ssl": bool(config.get("use_ssl", True)),
            "folder": str(config.get("folder") or "INBOX"),
        }, ensure_ascii=False)
        self.db.commit()
        self._store_credential(row, password)
        self._audit("connector.connect", "ok", {"type": self.type, "provider": "imap", "host": host})
        return {"type": self.type, "provider": "imap", "status": "connected"}

    def status(self) -> dict:
        row = self._row()
        cfg = json.loads(row.config_json) if row and row.config_json else {}
        return {
            "type": self.type, "provider": cfg.get("provider", "imap"),
            "status": row.status if row else "disconnected",
            "scopes": json.loads(row.scopes_json) if row else [],
            "expires_at": row.expires_at.isoformat() if row and row.expires_at else None,
        }

    def tools(self) -> list[ToolSpec]:
        return [ToolSpec(name=a, kind=k, risk_level=r) for a, (_, k, r) in ACTION_TABLE.items() if _[0] == "mail"]

    def revoke(self) -> None:
        row = self._row()
        if row is not None:
            self._delete_credentials(row)
            row.status = "disconnected"
            self.db.commit()
        self._audit("connector.revoke", "ok", {"type": self.type})

    def _backend(self):
        from .crypto import decrypt_token
        from .mail import ImapMailBackend, MailNotConfigured

        row = self._require_connected()
        cfg = json.loads(row.config_json) if row.config_json else {}
        cred = (
            self.db.query(Credential)
            .filter(Credential.connector_id == row.id)
            .first()
        )
        if cred is None or cred.encrypted_access_token is None:
            raise MailNotConfigured("mail connector has no stored password — reconnect it")
        return ImapMailBackend(
            host=cfg.get("imap_host", ""), port=int(cfg.get("imap_port") or 993),
            username=cfg.get("imap_user", ""), password=decrypt_token(cred.encrypted_access_token),
            use_ssl=bool(cfg.get("use_ssl", True)), folder=cfg.get("folder") or "INBOX",
        )

    def execute(self, action: str, params: dict, idempotency_key: str) -> dict:
        from .mail import MailError, MailNotConfigured

        if action == "mail.draft":
            # Drafts live in the email_drafts table (reviewable in Lumen);
            # nothing is sent anywhere.
            from .models import EmailDraft

            to = params.get("to") or []
            if isinstance(to, str):
                to = [to]
            draft = EmailDraft(
                user_id=self.user_id, to_json=json.dumps(list(to), ensure_ascii=False),
                subject=str(params.get("subject") or ""), body=str(params.get("body") or ""),
            )
            self.db.add(draft)
            self.db.commit()
            self.db.refresh(draft)
            return {"draft_id": draft.id, "to": list(to), "subject": draft.subject}
        if action == "mail.read":
            try:
                backend = self._backend()
                if params.get("uid"):
                    msg = backend.read_message(str(params["uid"]))
                    return {"uid": msg.uid, "subject": msg.subject, "from": msg.from_,
                            "date": msg.date, "body": msg.body}
                messages = backend.list_messages(limit=int(params.get("limit") or 20))
                return {"messages": [
                    {"uid": m.uid, "subject": m.subject, "from": m.from_,
                     "date": m.date, "snippet": m.snippet} for m in messages
                ]}
            except (MailNotConfigured, MailError) as exc:
                raise ConnectorNotConfigured(str(exc)) from exc
        raise ConnectorError(f"mail connector cannot execute {action}")


class BrowserConnector(Connector):
    """Browser, read-only (Phase 3, plan p9): server-side fetch +
    text extraction for public pages. No auth, no cookies, no JS —
    connect() just marks it connected."""

    type = "browser"

    def authorize(self, config: dict | None = None) -> dict:
        row = self._row()
        if row is None:
            row = ConnectorRow(user_id=self.user_id, type=self.type, scopes_json=json.dumps(["read"]), status="connected")
            self.db.add(row)
        else:
            row.status = "connected"
        self.db.commit()
        self._audit("connector.connect", "ok", {"type": self.type, "provider": "fetch"})
        return {"type": self.type, "provider": "fetch", "status": "connected"}

    def status(self) -> dict:
        row = self._row()
        return {
            "type": self.type, "provider": "fetch",
            "status": row.status if row else "disconnected",
            "scopes": json.loads(row.scopes_json) if row else [],
            "expires_at": row.expires_at.isoformat() if row and row.expires_at else None,
        }

    def tools(self) -> list[ToolSpec]:
        return [ToolSpec(name=a, kind=k, risk_level=r) for a, (_, k, r) in ACTION_TABLE.items() if _[0] == "browser"]

    def revoke(self) -> None:
        row = self._row()
        if row is not None:
            self._delete_credentials(row)
            row.status = "disconnected"
            self.db.commit()
        self._audit("connector.revoke", "ok", {"type": self.type})

    def execute(self, action: str, params: dict, idempotency_key: str) -> dict:
        if action != "browser.fetch":
            raise ConnectorError(f"browser connector cannot execute {action}")
        self._require_connected()
        from .browser import BrowserError, fetch_page_sync

        try:
            page = fetch_page_sync(str(params["url"]))
        except BrowserError as exc:
            raise ConnectorNotConfigured(str(exc)) from exc
        return {"url": page.url, "title": page.title, "text": page.text, "truncated": page.truncated}


class LocalNotesConnector(Connector):
    """Notes via a local markdown store (Phase 4, plan p9).

    Provider interface: ``notes_provider`` is "local" — one real
    markdown file per note under NOTES_ROOT/<user_id>/<note_id>.md
    (``# <title>`` header, then the body). The notes table indexes
    the files; deleting a note deletes its file, so no user content
    is left behind. A future provider (e.g. a notes-app API) only
    needs to implement this same class shape and be selected by
    config — the engine and the routes never touch the files
    directly.

    Authorisation: connect() takes optional config
    {expires_in_seconds} (default: notes_default_expiry_days). The
    connector row's expires_at is the authorisation deadline; once
    it passes, status() reports "expired" and every execute() raises
    ConnectorNotConfigured telling the user to reconnect — the
    prototype's expired-notes state, enforced instead of displayed.
    Reconnect is the same connect endpoint: one click, no new
    credentials for the local provider, expiry renewed.
    """

    type = "notes"

    def __init__(self, db: Session, user_id: str):
        super().__init__(db, user_id)
        self.root = Path(settings.notes_root) / user_id

    # -- authorisation / expiry --------------------------------------
    def _expiry_from_config(self, config: dict | None) -> datetime:
        seconds = None
        if config:
            try:
                seconds = int(config.get("expires_in_seconds"))
            except (TypeError, ValueError):
                seconds = None
        from datetime import timedelta

        if seconds is None:
            return _now() + timedelta(days=settings.notes_default_expiry_days)
        return _now() + timedelta(seconds=seconds)

    def _is_expired(self, row: ConnectorRow | None) -> bool:
        if row is None or row.expires_at is None:
            return False
        exp = row.expires_at
        if exp.tzinfo is None:  # SQLite stores datetimes naive
            exp = exp.replace(tzinfo=timezone.utc)
        return _now() >= exp

    def authorize(self, config: dict | None = None) -> dict:
        row = self._row()
        if row is None:
            row = ConnectorRow(
                user_id=self.user_id, type=self.type,
                scopes_json=json.dumps(["read", "write"]), status="connected",
            )
            self.db.add(row)
        else:
            row.status = "connected"
            row.scopes_json = json.dumps(["read", "write"])
        row.expires_at = self._expiry_from_config(config)
        row.config_json = json.dumps({"provider": "local"}, ensure_ascii=False)
        self.db.commit()
        self._audit("connector.connect", "ok", {"type": self.type, "provider": "local"})
        return {"type": self.type, "provider": "local", "status": "connected"}

    def status(self) -> dict:
        row = self._row()
        if row is not None and self._is_expired(row) and row.status != "expired":
            row.status = "expired"
            self.db.commit()
        return {
            "type": self.type, "provider": "local",
            "status": row.status if row else "disconnected",
            "scopes": json.loads(row.scopes_json) if row else [],
            "expires_at": row.expires_at.isoformat() if row and row.expires_at else None,
        }

    def tools(self) -> list[ToolSpec]:
        return [ToolSpec(name=a, kind=k, risk_level=r) for a, (_, k, r) in ACTION_TABLE.items() if _[0] == "notes"]

    def revoke(self) -> None:
        row = self._row()
        if row is not None:
            self._delete_credentials(row)
            row.status = "disconnected"
            row.expires_at = None
            self.db.commit()
        self._audit("connector.revoke", "ok", {"type": self.type})

    # -- execution ----------------------------------------------------
    def _require_usable(self) -> ConnectorRow:
        row = self._row()
        if row is None or row.status == "disconnected":
            raise ConnectorNotConfigured("notes connector is not connected")
        if self._is_expired(row):
            if row.status != "expired":
                row.status = "expired"
                self.db.commit()
            raise ConnectorNotConfigured(
                "notes authorisation expired — reconnect the notes connector to continue"
            )
        return row

    def _physical(self, note_id: str) -> Path:
        return self.root / f"{note_id}.md"

    @staticmethod
    def _render(title: str, content: str) -> str:
        return f"# {title.strip()}\n\n{content}"

    @staticmethod
    def _read_body(text: str) -> str:
        lines = text.splitlines()
        if lines and lines[0].startswith("# "):
            return "\n".join(lines[1:]).lstrip("\n")
        return text

    def execute(self, action: str, params: dict, idempotency_key: str) -> dict:
        from .models import Note

        self._require_usable()
        if action == "notes.list":
            rows = (
                self.db.query(Note)
                .filter(Note.user_id == self.user_id)
                .order_by(Note.updated_at.desc())
                .all()
            )
            return {"notes": [
                {"id": r.id, "title": r.title, "updated_at": r.updated_at.isoformat()}
                for r in rows
            ]}
        if action == "notes.read":
            row = self.db.query(Note).filter(Note.user_id == self.user_id, Note.id == params["note_id"]).first()
            if row is None:
                raise ConnectorError(f"note not found: {params['note_id']}")
            physical = Path(row.storage_path)
            if not physical.exists():
                raise ConnectorError(f"note file missing on disk: {row.title}")
            return {"id": row.id, "title": row.title, "content": self._read_body(physical.read_text(encoding="utf-8")),
                    "updated_at": row.updated_at.isoformat()}
        if action == "notes.create":
            import uuid

            title = str(params.get("title") or "未命名笔记").strip()[:200]
            content = str(params.get("content") or "")
            note_id = uuid.uuid4().hex
            physical = self._physical(note_id)
            physical.parent.mkdir(parents=True, exist_ok=True)
            physical.write_text(self._render(title, content), encoding="utf-8")
            row = Note(user_id=self.user_id, id=note_id, title=title, storage_path=str(physical))
            self.db.add(row)
            self.db.commit()
            self.db.refresh(row)
            return {"note_id": row.id, "title": row.title}
        if action == "notes.update":
            row = self.db.query(Note).filter(Note.user_id == self.user_id, Note.id == params["note_id"]).first()
            if row is None:
                raise ConnectorError(f"note not found: {params['note_id']}")
            title = str(params.get("title") or row.title).strip()[:200]
            content = params.get("content")
            if content is None:
                physical = Path(row.storage_path)
                content = self._read_body(physical.read_text(encoding="utf-8")) if physical.exists() else ""
            physical = Path(row.storage_path)
            physical.parent.mkdir(parents=True, exist_ok=True)
            physical.write_text(self._render(title, str(content)), encoding="utf-8")
            row.title = title
            row.updated_at = _now()
            self.db.commit()
            return {"note_id": row.id, "title": row.title}
        if action == "notes.delete":
            row = self.db.query(Note).filter(Note.user_id == self.user_id, Note.id == params["note_id"]).first()
            if row is None:
                raise ConnectorError(f"note not found: {params['note_id']}")
            physical = Path(row.storage_path)
            if physical.exists():
                physical.unlink()
            self.db.delete(row)
            self.db.commit()
            return {"note_id": params["note_id"], "deleted": True}
        raise ConnectorError(f"notes connector cannot execute {action}")


def get_connector(db: Session, user_id: str, connector_type: str) -> Connector:
    if connector_type == "calendar":
        if settings.calendar_provider == "caldav":
            return CalDAVCalendarConnector(db, user_id)
        return LocalCalendarConnector(db, user_id)
    if connector_type == "drive":
        if settings.drive_provider == "s3":
            return S3DriveConnector(db, user_id)
        return LocalDriveConnector(db, user_id)
    if connector_type == "todo":
        return LumenTodoConnector(db, user_id)
    if connector_type == "mail":
        return ImapMailConnector(db, user_id)
    if connector_type == "browser":
        return BrowserConnector(db, user_id)
    if connector_type == "notes":
        return LocalNotesConnector(db, user_id)
    raise ConnectorNotConfigured(f"unknown connector type {connector_type}")


def get_connector_status(db: Session, user_id: str, connector_type: str) -> dict:
    if connector_type not in IMPLEMENTED_TYPES:
        row = (
            db.query(ConnectorRow)
            .filter(ConnectorRow.user_id == user_id, ConnectorRow.type == connector_type)
            .first()
        )
        return {
            "type": connector_type, "provider": None,
            "status": row.status if row else "disconnected",
            "scopes": [], "expires_at": None,
            "note": "not implemented",
        }
    return get_connector(db, user_id, connector_type).status()
