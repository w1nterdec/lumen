"""Phase 4 tests — notes connector (expiry + reconnect), usage cap
circuit-breaker, data export, account deletion, backup/restore
round-trip, extended health, JSON logging.

Real DB + HTTP stack. Notes are real markdown files under a tmp
NOTES_ROOT; the backup drill runs the real infra/backup.sh +
infra/restore.sh against a scratch SQLite database (Postgres path
is scripted but cannot run in this sandbox — no Docker/pg_dump).
No fake data from the app itself.
"""
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.config import settings
from app.database import Base, get_db
from app.deps import get_session_factory
from app.logging_config import JsonFormatter
from app.main import app
from app.models import Note, UsageRecord, User
from app.openrouter import ChatUsage, get_openrouter_client
from app.usage import record_usage

from conftest import register

REPO_ROOT = Path(__file__).resolve().parents[3]


class FakeChat:
    """Minimal OpenRouter stand-in for the chat endpoint."""

    def __init__(self, usage=None):
        self.usage = usage or ChatUsage(prompt_tokens=60, completion_tokens=40)

    async def stream_chat(self, model, messages):
        yield "你好，这是真实流式回复。", self.usage

    async def chat_complete(self, model, messages):
        return "ok", self.usage


@pytest.fixture()
def p4(tmp_path, monkeypatch):
    """TestClient with a per-test DB, tmp drive + notes roots."""
    monkeypatch.setattr(settings, "drive_root", str(tmp_path / "drive"))
    monkeypatch.setattr(settings, "notes_root", str(tmp_path / "notes"))
    monkeypatch.setattr(settings, "daily_token_cap", 100_000)
    db_path = tmp_path / "p4.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_openrouter_client] = lambda: FakeChat()
    # The chat SSE generator opens its own session via the factory —
    # point it at the test engine too (same pattern as test_chat.py).
    app.dependency_overrides[get_session_factory] = lambda: TestingSession
    with TestClient(app) as c:
        yield c, tmp_path, engine, TestingSession
    app.dependency_overrides.clear()
    engine.dispose()


def _auth(c, email="dev@example.com"):
    r = register(c, email=email)
    assert r.status_code == 201, r.text
    tok = r.json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def _connect_notes(c, h, config=None):
    r = c.post("/connectors/notes/connect", json={"config": config or {}}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "connected"
    return r.json()


# --- notes connector ----------------------------------------------------


def test_notes_crud_real_markdown_files(p4):
    c, tmp_path, _, _ = p4
    h = _auth(c)
    assert c.get("/notes", headers=h).status_code == 503  # not connected yet
    _connect_notes(c, h)

    r = c.post("/notes", json={"title": "购物清单", "content": "- 咖啡\n- 牛奶"}, headers=h)
    assert r.status_code == 201, r.text
    note = r.json()
    assert note["title"] == "购物清单" and note["content"] == "- 咖啡\n- 牛奶"

    # The content is a real markdown file on disk, not a DB blob.
    md_files = list((tmp_path / "notes").rglob("*.md"))
    assert len(md_files) == 1
    assert md_files[0].read_text(encoding="utf-8") == "# 购物清单\n\n- 咖啡\n- 牛奶"

    r = c.get("/notes", headers=h)
    assert [n["title"] for n in r.json()] == ["购物清单"]
    r = c.get(f"/notes/{note['id']}", headers=h)
    assert r.json()["content"] == "- 咖啡\n- 牛奶"

    r = c.patch(f"/notes/{note['id']}", json={"content": "- 咖啡\n- 牛奶\n- 面包"}, headers=h)
    assert r.status_code == 200 and r.json()["content"].endswith("- 面包")
    assert "面包" in md_files[0].read_text(encoding="utf-8")

    r = c.delete(f"/notes/{note['id']}", headers=h)
    assert r.status_code == 200
    assert c.get("/notes", headers=h).json() == []
    assert not md_files[0].exists()  # file really deleted with the row


def test_notes_expiry_and_one_click_reconnect(p4):
    c, tmp_path, _, _ = p4
    h = _auth(c)
    # Connect with an already-lapsed authorisation: the prototype's
    # "授权已过期" state, produced for real.
    r = c.post("/connectors/notes/connect", json={"config": {"expires_in_seconds": 0}}, headers=h)
    assert r.status_code == 200
    by_type = {x["type"]: x for x in c.get("/connectors", headers=h).json()}
    assert by_type["notes"]["status"] == "expired"
    assert by_type["notes"]["expires_at"] is not None

    # Expired: reads and writes refuse (503), nothing is faked.
    assert c.get("/notes", headers=h).status_code == 503
    assert c.post("/notes", json={"title": "x", "content": "y"}, headers=h).status_code == 503

    # One-click reconnect: same endpoint, no new credentials, expiry renewed.
    _connect_notes(c, h)
    by_type = {x["type"]: x for x in c.get("/connectors", headers=h).json()}
    assert by_type["notes"]["status"] == "connected"
    r = c.post("/notes", json={"title": "重连后", "content": "能写了"}, headers=h)
    assert r.status_code == 201


def test_notes_isolation(p4):
    c, tmp_path, _, _ = p4
    h_a = _auth(c, "a@example.com")
    h_b = _auth(c, "b@example.com")
    _connect_notes(c, h_a)
    _connect_notes(c, h_b)
    note = c.post("/notes", json={"title": "A 的笔记", "content": "秘密"}, headers=h_a).json()
    assert c.get("/notes", headers=h_b).json() == []
    assert c.get(f"/notes/{note['id']}", headers=h_b).status_code == 404
    assert c.delete(f"/notes/{note['id']}", headers=h_b).status_code == 404
    assert c.get(f"/notes/{note['id']}", headers=h_a).status_code == 200


def test_notes_create_via_task_and_approval(p4):
    from app.main import app as _app
    from app.openrouter import get_openrouter_client as _dep

    c, tmp_path, _, _ = p4
    h = _auth(c)
    _connect_notes(c, h)
    # Rule-based planner (no model key) handles the notes scenario.
    _app.dependency_overrides[_dep] = lambda: None
    try:
        r = c.post("/tasks", json={"prompt": "记笔记：今日想法\n今天把周报流程跑通了。"}, headers=h)
    finally:
        _app.dependency_overrides[_dep] = lambda: FakeChat()
    assert r.status_code == 201, r.text
    task = r.json()
    assert task["status"] == "awaiting_approval"  # notes.create is L1
    card = c.get("/approvals", headers=h).json()[0]
    assert card["action"] == "notes.create" and card["risk_level"] == "L1"
    r = c.post(f"/approvals/{card['id']}/approve", json={"scope": "once"}, headers=h)
    assert r.status_code == 200, r.text
    assert c.get(f"/tasks/{task['id']}", headers=h).json()["status"] == "done"
    notes = c.get("/notes", headers=h).json()
    assert [n["title"] for n in notes] == ["今日想法"]
    assert c.get(f"/notes/{notes[0]['id']}", headers=h).json()["content"] == "今天把周报流程跑通了。"


# --- usage cap ------------------------------------------------------------


def test_usage_cap_blocks_chat_and_reports_quota(p4, monkeypatch):
    c, tmp_path, engine, TestingSession = p4
    h = _auth(c)
    monkeypatch.setattr(settings, "daily_token_cap", 100)

    # Seed 60 tokens of real usage for today (one fake chat call).
    r = c.post("/conversations", json={"title": "t"}, headers=h)
    conv_id = r.json()["id"]
    r = c.post(f"/conversations/{conv_id}/messages", json={"content": "你好"}, headers=h)
    assert r.status_code == 200, r.text
    assert '"type": "done"' in r.text  # FakeChat usage is 60 in + 40 out = 100

    q = c.get("/me/usage", headers=h).json()
    assert q["plan"] == "free"
    assert q["daily_token_cap"] == 100
    assert q["tokens_used_today"] == 100
    assert q["tokens_remaining_today"] == 0
    assert q["blocked"] is True
    assert q["total_tokens_in"] == 60 and q["total_tokens_out"] == 40

    # The next model call is refused with 429 — no more spend.
    r = c.post(f"/conversations/{conv_id}/messages", json={"content": "再说一句"}, headers=h)
    assert r.status_code == 429, r.text
    assert "cap" in r.json()["detail"]


def test_usage_cap_blocks_planner(p4, monkeypatch):
    c, tmp_path, engine, TestingSession = p4
    h = _auth(c)
    monkeypatch.setattr(settings, "daily_token_cap", 10)
    # Seed usage past the cap directly (record_usage is the real meter).
    db = TestingSession()
    user = db.query(User).first()
    record_usage(db, user.id, "openai/gpt-4o-mini", "chat",
                 ChatUsage(prompt_tokens=8, completion_tokens=5))
    db.close()
    # Any prompt needing the model planner is refused with 429.
    r = c.post("/tasks", json={"prompt": "帮我随便做点什么"}, headers=h)
    assert r.status_code == 429, r.text


# --- export + account deletion -------------------------------------------


def test_export_contains_everything_and_no_secrets(p4):
    c, tmp_path, _, _ = p4
    h = _auth(c)
    _connect_notes(c, h)
    conv = c.post("/conversations", json={"title": "导出测试"}, headers=h).json()
    c.post(f"/conversations/{conv['id']}/messages", json={"content": "你好"}, headers=h)
    c.post("/memories", json={"content": "喜欢 ILLIT", "kind": "preference"}, headers=h)
    c.post("/connectors/todo/connect", json={}, headers=h)
    c.post("/todos", json={"title": "买咖啡"}, headers=h)
    c.post("/notes", json={"title": "导出笔记", "content": "笔记正文"}, headers=h)
    _connect_notes(c, h)  # already connected; no-op re-connect

    r = c.get("/me/export", headers=h)
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers.get("content-disposition", "")
    data = r.json()
    assert data["user"]["email"] == "dev@example.com"
    assert data["conversations"][0]["messages"][0]["content"] == "你好"
    assert any(m["content"] == "喜欢 ILLIT" for m in data["memories"])
    assert data["todos"][0]["title"] == "买咖啡"
    assert data["notes"][0]["content"] == "笔记正文"
    assert data["usage"][0]["calls"] >= 1
    blob = json.dumps(data, ensure_ascii=False)
    assert "dev-password-123" not in blob
    assert "password_hash" not in blob
    assert "encrypted" not in blob.lower()
    assert "OPENROUTER" not in blob


def test_delete_account_removes_everything(p4):
    c, tmp_path, engine, TestingSession = p4
    h = _auth(c)
    _connect_notes(c, h)
    c.post("/notes", json={"title": "待删笔记", "content": "x"}, headers=h)
    c.post("/memories", json={"content": "待删记忆", "kind": "fact"}, headers=h)
    conv = c.post("/conversations", json={"title": "t"}, headers=h).json()
    c.post(f"/conversations/{conv['id']}/messages", json={"content": "hi"}, headers=h)
    # A drive file, so the physical deletion is also exercised.
    c.post("/connectors/drive/connect", json={}, headers=h)
    c.post("/drive/files", json={"path": "Notes/a.md", "content": "纪要"}, headers=h)

    # Wrong confirmation is refused; nothing is deleted.
    r = c.request("DELETE", "/me", json={"confirm": "not-my-email"}, headers=h)
    assert r.status_code == 400
    assert c.get("/me/usage", headers=h).status_code == 200

    r = c.request("DELETE", "/me", json={"confirm": "dev@example.com"}, headers=h)
    assert r.status_code == 200 and r.json()["deleted"] is True

    # The old token no longer authenticates; login fails; the email
    # can register again as a brand-new account.
    assert c.get("/me/usage", headers=h).status_code == 401
    assert c.post("/auth/login", json={"email": "dev@example.com", "password": "dev-password-123"}).status_code == 401
    assert register(c).status_code == 201

    # Rows and files are really gone.
    db = TestingSession()
    assert db.query(User).count() == 1  # only the re-registered account
    assert db.query(Note).count() == 0
    assert db.query(UsageRecord).count() == 0
    db.close()
    user_dirs = [d for d in (tmp_path / "drive").iterdir()] if (tmp_path / "drive").exists() else []
    note_dirs = [d for d in (tmp_path / "notes").iterdir()] if (tmp_path / "notes").exists() else []
    assert user_dirs == [] and note_dirs == []


# --- backup / restore drill ------------------------------------------------


def test_backup_restore_round_trip_sqlite(tmp_path):
    """The real infra scripts, end to end, on a scratch SQLite DB."""
    db_file = tmp_path / "drill.db"
    drive_root = tmp_path / "drive"
    notes_root = tmp_path / "notes"
    backup_dir = tmp_path / "backups"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    user = User(email="drill@example.com", password_hash="x")
    db.add(user)
    db.commit()
    note = Note(user_id=user.id, title="演练笔记", storage_path=str(notes_root / user.id / "n1.md"))
    db.add(note)
    db.commit()
    (notes_root / user.id).mkdir(parents=True)
    (notes_root / user.id / "n1.md").write_text("# 演练笔记\n\n正文", encoding="utf-8")
    (drive_root / user.id).mkdir(parents=True)
    (drive_root / user.id / "a.txt").write_text("drive file", encoding="utf-8")
    db.close()
    engine.dispose()

    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{db_file}",
        "DRIVE_ROOT": str(drive_root),
        "NOTES_ROOT": str(notes_root),
        "BACKUP_DIR": str(backup_dir),
    }
    r = subprocess.run(["bash", str(REPO_ROOT / "infra" / "backup.sh")],
                       env=env, capture_output=True, text=True, cwd=REPO_ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
    archives = list(backup_dir.glob("lumen-backup-*.tar.gz"))
    assert len(archives) == 1
    manifest = json.loads(subprocess.run(
        ["tar", "-xzf", str(archives[0]), "-O", "./manifest.json"],
        capture_output=True, text=True, check=True).stdout)
    assert manifest["database"] == "sqlite"

    # Disaster: wipe the DB file and both file trees.
    db_file.unlink()
    import shutil

    shutil.rmtree(drive_root)
    shutil.rmtree(notes_root)

    r = subprocess.run(["bash", str(REPO_ROOT / "infra" / "restore.sh"), str(archives[0])],
                       env=env, capture_output=True, text=True, cwd=REPO_ROOT)
    assert r.returncode == 0, r.stdout + r.stderr

    engine2 = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Session2 = sessionmaker(bind=engine2)
    db2 = Session2()
    assert db2.query(User).filter(User.email == "drill@example.com").count() == 1
    assert db2.query(Note).filter(Note.title == "演练笔记").count() == 1
    db2.close()
    engine2.dispose()
    assert (notes_root / user.id / "n1.md").read_text(encoding="utf-8") == "# 演练笔记\n\n正文"
    assert (drive_root / user.id / "a.txt").read_text(encoding="utf-8") == "drive file"


# --- health + logging -------------------------------------------------------


def test_health_reports_db_and_redis(p4):
    c, tmp_path, _, _ = p4
    r = c.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert data["version"] == "0.5.0" and data["phase"] == 4
    # No Redis in this sandbox: degraded, not a crash — and the DB
    # check is honest about what it found.
    assert data["checks"]["database"]["status"] == "ok"
    assert data["checks"]["redis"]["status"] in ("ok", "unavailable")
    assert data["status"] in ("ok", "degraded")


def test_json_logging_is_parseable():
    record = logging.LogRecord(
        name="lumen.test", level=logging.INFO, pathname=__file__,
        lineno=1, msg="hello %s", args=("world",), exc_info=None,
    )
    record.user_id = "u1"
    line = JsonFormatter().format(record)
    parsed = json.loads(line)
    assert parsed["level"] == "INFO" and parsed["message"] == "hello world"
    assert parsed["user_id"] == "u1" and "ts" in parsed
