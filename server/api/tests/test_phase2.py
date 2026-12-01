"""Phase 2 tests — task engine, approvals, connectors, undo.

Real DB + HTTP stack, fake planner (stands in for OpenRouter) and
real local connectors (drive on a tmp dir, calendar/todo in the DB).
No network, no API key, no fake data from the app itself.
"""
import json
import os
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.openrouter import ChatUsage, get_openrouter_client

from conftest import register


REPORT_PLAN = {
    "title": "整理会议纪要为周报",
    "steps": [
        {"action": "drive.read_file", "target": "Notes/1.md", "params": {"path": "Notes/1.md"}, "summary": "读取纪要 1"},
        {"action": "drive.read_file", "target": "Notes/2.md", "params": {"path": "Notes/2.md"}, "summary": "读取纪要 2"},
        {"action": "report.generate", "target": "周报草稿", "params": {}, "summary": "生成周报草稿"},
        {"action": "drive.create_file", "target": "/Reports/2026-12-01-周报.md", "params": {"path": "/Reports/2026-12-01-周报.md"}, "summary": "写入周报"},
    ],
}


class FakePlanner:
    """Stands in for OpenRouter's plan model: returns a fixed JSON plan."""

    def __init__(self, plan=None):
        self.plan = plan if plan is not None else REPORT_PLAN
        self.calls = []

    async def chat_complete(self, model, messages):
        self.calls.append({"model": model, "messages": messages})
        return json.dumps(self.plan, ensure_ascii=False), ChatUsage(prompt_tokens=30, completion_tokens=20)

    async def stream_chat(self, model, messages):
        yield "", ChatUsage(prompt_tokens=0, completion_tokens=0)


@pytest.fixture()
def p2(tmp_path, monkeypatch):
    """TestClient with a fake planner, a per-test DB, and a tmp drive root."""
    monkeypatch.setattr(settings, "drive_root", str(tmp_path / "drive"))
    fake = FakePlanner()
    db_path = tmp_path / "p2.db"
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
    app.dependency_overrides[get_openrouter_client] = lambda: fake
    with TestClient(app) as c:
        c.fake = fake
        c.session_factory = TestingSession
        yield c
    app.dependency_overrides.clear()
    engine.dispose()


def _auth(c, email="dev@example.com"):
    register(c, email=email)
    r = c.post("/auth/login", json={"email": email, "password": "dev-password-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _connect(c, h, ctype):
    r = c.post(f"/connectors/{ctype}/connect", json={}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _setup_report_notes(c, h):
    _connect(c, h, "drive")
    for name, content in [
        ("Notes/1.md", "# 会议纪要 1\n- 决议：上线灰度 10%"),
        ("Notes/2.md", "# 会议纪要 2\n- 决议：周五前完成回归测试"),
    ]:
        r = c.post("/drive/files", json={"path": name, "content": content}, headers=h)
        assert r.status_code == 201, r.text


def _create_report_task(c, h):
    r = c.post("/tasks", json={"prompt": "把三份会议纪要整理成周报，写到 /Reports/2026-12-01-周报.md"}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_prototype_scenario_end_to_end(p2):
    """Plan p11 demo milestone: notes -> weekly report -> approval -> really written to drive."""
    h = _auth(p2)
    _connect(p2, h, "calendar")
    _connect(p2, h, "todo")
    _setup_report_notes(p2, h)

    task = _create_report_task(p2, h)
    assert task["status"] == "awaiting_approval"
    steps = {s["seq"]: s for s in task["steps"]}
    assert steps[0]["status"] == "done" and steps[1]["status"] == "done"
    assert steps[2]["status"] == "done"  # report generated
    assert steps[3]["status"] == "pending"  # write step waits on approval
    assert steps[2]["output"]["generated"].startswith("# 周报")
    assert "上线灰度" in steps[2]["output"]["generated"]

    # The approval card must be complete (plan p8) — no blind signing.
    r = p2.get("/approvals", headers=h)
    assert r.status_code == 200
    cards = r.json()
    assert len(cards) == 1
    card = cards[0]
    assert card["action"] == "drive.create_file"
    assert card["target"] == "/Reports/2026-12-01-周报.md"
    assert card["risk_level"] == "L1"
    assert card["params"]["path"] == "/Reports/2026-12-01-周报.md"
    assert card["diff"]["after"].startswith("new file")
    assert card["revocable"] is True and card["revoke_window_hours"] == 24
    assert card["rejection_effect"]
    assert card["requires_second_confirm"] is False

    # Approve once -> the write really happens.
    r = p2.post(f"/approvals/{card['id']}/approve", json={"scope": "once"}, headers=h)
    assert r.status_code == 200, r.text
    r = p2.get(f"/tasks/{task['id']}", headers=h)
    assert r.json()["status"] == "done"
    r = p2.get("/drive/files", headers=h)
    names = [f["name"] for f in r.json()]
    assert "Reports/2026-12-01-周报.md" in names
    fid = next(f["id"] for f in r.json() if f["name"] == "Reports/2026-12-01-周报.md")
    r = p2.get(f"/drive/files/{fid}/content", headers=h)
    assert "上线灰度 10%" in r.json()["content"]
    assert "回归测试" in r.json()["content"]


def test_reject_suspends_task_and_writes_nothing(p2):
    h = _auth(p2)
    _setup_report_notes(p2, h)
    task = _create_report_task(p2, h)
    card = p2.get("/approvals", headers=h).json()[0]
    r = p2.post(f"/approvals/{card['id']}/reject", json={}, headers=h)
    assert r.status_code == 200
    r = p2.get(f"/tasks/{task['id']}", headers=h)
    body = r.json()
    assert body["status"] == "suspended"
    assert body["steps"][3]["status"] == "skipped"
    names = [f["name"] for f in p2.get("/drive/files", headers=h).json()]
    assert "Reports/2026-12-01-周报.md" not in names


def test_illegal_transitions_are_409(p2):
    h = _auth(p2)
    _setup_report_notes(p2, h)
    task = _create_report_task(p2, h)
    card = p2.get("/approvals", headers=h).json()[0]
    p2.post(f"/approvals/{card['id']}/approve", json={"scope": "once"}, headers=h)
    assert p2.get(f"/tasks/{task['id']}", headers=h).json()["status"] == "done"
    # done is terminal: cancel / pause / resume / retry all 409.
    for action in ("cancel", "pause", "resume", "retry"):
        r = p2.post(f"/tasks/{task['id']}/{action}", json={}, headers=h)
        assert r.status_code == 409, (action, r.text)
    # Deciding an already-decided card is 409.
    r = p2.post(f"/approvals/{card['id']}/approve", json={"scope": "once"}, headers=h)
    assert r.status_code == 409


def test_retry_from_failed_step(p2):
    """A missing notes file fails the task; adding the file + retry
    resumes from the failed step (done steps are not re-run)."""
    h = _auth(p2)
    _connect(p2, h, "drive")
    p2.fake.plan = {
        "title": "读缺失的纪要",
        "steps": [
            {"action": "drive.read_file", "target": "Notes/missing.md", "params": {"path": "Notes/missing.md"}, "summary": "读缺失纪要"},
            {"action": "report.generate", "target": "周报草稿", "params": {}, "summary": "生成草稿"},
            {"action": "drive.create_file", "target": "/Reports/retry-周报.md", "params": {"path": "/Reports/retry-周报.md"}, "summary": "写入周报"},
        ],
    }
    r = p2.post("/tasks", json={"prompt": "整理缺失纪要为周报"}, headers=h)
    assert r.status_code == 201, r.text
    task = r.json()
    assert task["status"] == "failed"
    assert task["steps"][0]["status"] == "failed"
    assert "not found" in (task["steps"][0]["error"] or "")

    r = p2.post("/drive/files", json={"path": "Notes/missing.md", "content": "# 纪要\n- 决议：补上了"}, headers=h)
    assert r.status_code == 201
    r = p2.post(f"/tasks/{task['id']}/retry", json={}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "awaiting_approval"  # write step still needs approval
    card = p2.get("/approvals", headers=h).json()[0]
    p2.post(f"/approvals/{card['id']}/approve", json={"scope": "once"}, headers=h)
    assert p2.get(f"/tasks/{task['id']}", headers=h).json()["status"] == "done"
    names = [f["name"] for f in p2.get("/drive/files", headers=h).json()]
    assert "Reports/retry-周报.md" in names


def test_idempotent_drive_create(p2):
    """Same idempotency key twice must not create a second file."""
    h = _auth(p2)
    _connect(p2, h, "drive")
    db = p2.session_factory()
    try:
        from app.connectors import LocalDriveConnector
        from app.models import File, User

        user = db.query(User).filter(User.email == "dev@example.com").first()
        conn = LocalDriveConnector(db, user.id)
        out1 = conn.execute("drive.create_file", {"path": "Notes/dup.md", "content": "v1"}, "key-123")
        out2 = conn.execute("drive.create_file", {"path": "Notes/dup.md", "content": "v2"}, "key-123")
        assert out2["deduped"] is True
        assert out1["file_id"] == out2["file_id"]
        rows = db.query(File).filter(File.user_id == user.id, File.name == "Notes/dup.md").all()
        assert len(rows) == 1
    finally:
        db.close()


def test_always_allow_grant_and_revoke(p2):
    h = _auth(p2)
    _setup_report_notes(p2, h)
    task1 = _create_report_task(p2, h)
    card = p2.get("/approvals", headers=h).json()[0]
    r = p2.post(f"/approvals/{card['id']}/approve", json={"scope": "always"}, headers=h)
    assert r.status_code == 200
    assert p2.get(f"/tasks/{task1['id']}", headers=h).json()["status"] == "done"

    # Second identical task: the grant skips the approval entirely.
    task2 = _create_report_task(p2, h)
    assert task2["status"] == "done"
    assert p2.get("/approvals", headers=h).json() == []

    # Revoke the grant from history; the third task asks again.
    r = p2.post(f"/approvals/{card['id']}/revoke-grant", json={}, headers=h)
    assert r.status_code == 200, r.text
    task3 = _create_report_task(p2, h)
    assert task3["status"] == "awaiting_approval"
    assert len(p2.get("/approvals", headers=h).json()) == 1


def test_remember_reject_auto_suspends(p2):
    h = _auth(p2)
    _setup_report_notes(p2, h)
    _create_report_task(p2, h)
    card = p2.get("/approvals", headers=h).json()[0]
    r = p2.post(f"/approvals/{card['id']}/reject", json={"remember_reject": True}, headers=h)
    assert r.status_code == 200
    task2 = _create_report_task(p2, h)
    assert task2["status"] == "suspended"
    assert task2["steps"][3]["status"] == "skipped"
    assert p2.get("/approvals", headers=h).json() == []  # not asked again


def test_undo_after_done_trashes_file(p2):
    h = _auth(p2)
    _setup_report_notes(p2, h)
    task = _create_report_task(p2, h)
    card = p2.get("/approvals", headers=h).json()[0]
    p2.post(f"/approvals/{card['id']}/approve", json={"scope": "once"}, headers=h)
    assert p2.get(f"/tasks/{task['id']}", headers=h).json()["status"] == "done"
    write_step = next(s for s in p2.get(f"/tasks/{task['id']}", headers=h).json()["steps"] if s["action"] == "drive.create_file")
    r = p2.post(f"/tasks/{task['id']}/steps/{write_step['id']}/undo", json={}, headers=h)
    assert r.status_code == 200, r.text
    undone = next(s for s in r.json()["steps"] if s["id"] == write_step["id"])
    assert undone["undone"] is True
    names = [f["name"] for f in p2.get("/drive/files", headers=h).json()]
    assert "Reports/2026-12-01-周报.md" not in names
    trashed = [f for f in p2.get("/drive/files?include_deleted=true", headers=h).json() if f["name"] == "Reports/2026-12-01-周报.md"]
    assert len(trashed) == 1 and trashed[0]["deleted_at"] is not None
    # Restore brings it back (recycle bin is real).
    r = p2.post(f"/drive/files/{trashed[0]['id']}/restore", json={}, headers=h)
    assert r.status_code == 200
    assert "Reports/2026-12-01-周报.md" in [f["name"] for f in p2.get("/drive/files", headers=h).json()]


def test_forbidden_action_rejected_by_planner(p2):
    h = _auth(p2)
    p2.fake.plan = {
        "title": "发邮件",
        "steps": [{"action": "mail.send", "target": "boss@example.com", "params": {"to": "boss@example.com"}, "summary": "发邮件"}],
    }
    r = p2.post("/tasks", json={"prompt": "发邮件给老板"}, headers=h)
    assert r.status_code == 503
    assert "forbidden" in r.json()["detail"]


def test_calendar_create_update_undo_and_diff(p2):
    h = _auth(p2)
    _connect(p2, h, "calendar")
    r = p2.post("/calendar/events", json={"title": "周会", "start_at": "2026-12-02T09:00:00+00:00", "end_at": "2026-12-02T10:00:00+00:00"}, headers=h)
    assert r.status_code == 201, r.text
    event_id = r.json()["id"]

    # Agent updates the event: L2 card must show before/after diff.
    p2.fake.plan = {
        "title": "改周会时间",
        "steps": [{"action": "calendar.update_event", "target": event_id, "params": {"event_id": event_id, "title": "周会（改期）"}, "summary": "改期"}],
    }
    r = p2.post("/tasks", json={"prompt": "把周会改名"}, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "awaiting_approval"
    card = p2.get("/approvals", headers=h).json()[0]
    assert card["risk_level"] == "L2"
    assert card["diff"]["before"]["title"] == "周会"
    assert card["diff"]["after"]["title"] == "周会（改期）"
    p2.post(f"/approvals/{card['id']}/approve", json={"scope": "once"}, headers=h)
    task_id = r.json()["id"]
    assert p2.get(f"/tasks/{task_id}", headers=h).json()["status"] == "done"
    events = p2.get("/calendar/events", headers=h).json()
    assert events[0]["title"] == "周会（改期）"
    # Undo restores the snapshot.
    step = next(s for s in p2.get(f"/tasks/{task_id}", headers=h).json()["steps"] if s["action"] == "calendar.update_event")
    r = p2.post(f"/tasks/{task_id}/steps/{step['id']}/undo", json={}, headers=h)
    assert r.status_code == 200
    assert p2.get("/calendar/events", headers=h).json()[0]["title"] == "周会"


def test_todos_and_connectors(p2):
    h = _auth(p2)
    r = p2.get("/connectors", headers=h)
    assert r.status_code == 200
    by_type = {c["type"]: c for c in r.json()}
    assert set(by_type) == {"calendar", "drive", "mail", "todo", "browser", "notes"}
    assert by_type["mail"]["status"] == "disconnected"
    assert by_type["notes"]["status"] == "disconnected"
    # Mail without config answers 503, never fake a connection.
    # Notes (Phase 4) now connects for real.
    assert p2.post("/connectors/mail/connect", json={}, headers=h).status_code == 503
    r = p2.post("/connectors/notes/connect", json={}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "connected"

    _connect(p2, h, "todo")
    r = p2.post("/todos", json={"title": "买咖啡"}, headers=h)
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert [t["title"] for t in p2.get("/todos", headers=h).json()] == ["买咖啡"]
    r = p2.post(f"/todos/{tid}/complete", json={}, headers=h)
    assert r.json()["done"] is True

    # Revoke really disconnects; a write afterwards fails, not fakes.
    r = p2.post("/connectors/todo/revoke", json={}, headers=h)
    assert r.json()["status"] == "disconnected"
    assert p2.post("/todos", json={"title": "再买"}, headers=h).status_code == 503


def test_user_isolation_tasks_approvals_files(p2):
    h_a = _auth(p2, email="a@example.com")
    h_b = _auth(p2, email="b@example.com")
    _setup_report_notes(p2, h_a)
    task = _create_report_task(p2, h_a)
    assert p2.get(f"/tasks/{task['id']}", headers=h_b).status_code == 404
    assert p2.get("/tasks", headers=h_b).json() == []
    assert p2.get("/approvals", headers=h_b).json() == []
    card = p2.get("/approvals", headers=h_a).json()[0]
    assert p2.post(f"/approvals/{card['id']}/approve", json={"scope": "once"}, headers=h_b).status_code == 404
    assert p2.get("/drive/files", headers=h_b).json() == []


def test_no_model_key_rule_based_plan_and_503(p2):
    """Without a planner key, known scenarios still plan; unknown ones 503."""
    from app.openrouter import get_openrouter_client as _g

    app.dependency_overrides[_g] = lambda: None
    try:
        h = _auth(p2)
        _setup_report_notes(p2, h)
        r = p2.post("/tasks", json={"prompt": "把会议纪要整理成周报"}, headers=h)
        assert r.status_code == 201, r.text
        assert r.json()["status"] == "awaiting_approval"
        r = p2.post("/tasks", json={"prompt": "帮我订一张去火星的票"}, headers=h)
        assert r.status_code == 503
        assert "OPENROUTER_API_KEY" in r.json()["detail"]
    finally:
        app.dependency_overrides[_g] = lambda: p2.fake
