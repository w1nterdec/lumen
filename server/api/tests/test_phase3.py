"""Phase 3 tests — mail (draft only), browser extraction, long-term
memory, scheduled tasks.

Real DB + HTTP stack. Mail is tested against a fake IMAP transport
(the app's IMAP parsing is real); the browser is tested against a
local stub HTTP server (no external network); schedules are fired
through the real scheduler with the rule-based planner (no model
key) and a fake planner. No fake data from the app itself.
"""
import asyncio
import email
import imaplib
import json
import os
import sys
import threading
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.config import settings
from app.database import Base, get_db
from app.deps import get_session_factory
from app.main import app
from app.openrouter import ChatUsage, get_openrouter_client

from conftest import register


# --- fake IMAP transport ------------------------------------------------

def _raw_message(subject, sender, body, date="Mon, 01 Dec 2026 09:00:00 +0000"):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["Date"] = date
    msg.set_content(body)
    return msg.as_bytes()


MAILBOX = {
    "1": _raw_message("欢迎使用 Lumen", "team@example.com", "你好，这是第一封测试邮件。"),
    "2": _raw_message("周报提醒", "boss@example.com", "请在周五前交周报。"),
}


class FakeIMAP:
    """Minimal IMAP4_SSL stand-in: login/select/search/fetch/logout."""

    def __init__(self, host, port, timeout=None):
        self.host = host
        self.port = port
        self.logged_in = False

    def login(self, user, password):
        if password == "wrong-password":
            raise imaplib.IMAP4.error("bad login")
        self.logged_in = True
        return "OK", [b"logged in"]

    def select(self, folder, readonly=True):
        assert self.logged_in
        return "OK", [str(len(MAILBOX)).encode()]

    def search(self, charset, criterion):
        return "OK", [" ".join(sorted(MAILBOX)).encode()]

    def fetch(self, uid, parts):
        raw = MAILBOX.get(str(uid))
        if raw is None:
            return "NO", [b"not found"]
        if "HEADER" in parts:
            head = raw.split(b"\n\n", 1)[0] + b"\n\n"
            return "OK", [(f"{uid} (RFC822.HEADER {{{len(head)}}})".encode(), head), b")"]
        return "OK", [(f"{uid} (RFC822 {{{len(raw)}}})".encode(), raw), b")"]

    def logout(self):
        self.logged_in = False
        return "OK", [b"bye"]


class FakePlanner:
    def __init__(self, plan=None):
        self.plan = plan

    async def chat_complete(self, model, messages):
        return json.dumps(self.plan, ensure_ascii=False), ChatUsage(prompt_tokens=10, completion_tokens=5)

    async def stream_chat(self, model, messages):
        yield "", ChatUsage(prompt_tokens=0, completion_tokens=0)


class FakeChatClient:
    """Records the context it was given (for the memory-in-context test)."""

    def __init__(self):
        self.stream_calls = []

    async def stream_chat(self, model, messages):
        self.stream_calls.append({"model": model, "messages": messages})
        yield "ok", None
        yield "", ChatUsage(prompt_tokens=5, completion_tokens=2)

    async def chat_complete(self, model, messages):
        return "摘要。", ChatUsage(prompt_tokens=5, completion_tokens=2)


@pytest.fixture()
def p3(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "drive_root", str(tmp_path / "drive"))
    monkeypatch.setattr(settings, "browser_allow_private", True)
    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeIMAP)
    fake = FakePlanner()
    db_path = tmp_path / "p3.db"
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
    app.dependency_overrides[get_session_factory] = lambda: TestingSession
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


def _connect_mail(c, h, password="app-password-123"):
    r = c.post("/connectors/mail/connect", json={
        "config": {"imap_host": "imap.example.com", "imap_port": 993,
                   "imap_user": "dev@example.com", "imap_password": password}
    }, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# --- mail ---------------------------------------------------------------

def test_mail_unconnected_is_503(p3):
    h = _auth(p3)
    assert p3.get("/mail/messages", headers=h).status_code == 503
    assert p3.get("/connectors/mail", headers=h).json()["status"] == "disconnected"


def test_mail_list_and_read_real_imap_parsing(p3):
    h = _auth(p3)
    _connect_mail(p3, h)
    r = p3.get("/mail/messages", headers=h)
    assert r.status_code == 200, r.text
    msgs = r.json()
    assert len(msgs) == 2
    subjects = {m["subject"] for m in msgs}
    assert subjects == {"欢迎使用 Lumen", "周报提醒"}
    # Newest first (UID 2 first).
    assert msgs[0]["uid"] == "2"
    r = p3.get("/mail/messages/1", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["subject"] == "欢迎使用 Lumen"
    assert "第一封测试邮件" in r.json()["body"]
    # Reading mail never invents a send: there is no send endpoint.
    assert p3.post("/mail/send", json={}, headers=h).status_code == 404


def test_mail_bad_password_is_503_not_fake_mail(p3):
    h = _auth(p3)
    _connect_mail(p3, h, password="wrong-password")
    assert p3.get("/mail/messages", headers=h).status_code == 503


def test_mail_draft_only_via_api_and_via_planner(p3):
    h = _auth(p3)
    _connect_mail(p3, h)
    # Direct draft creation (user action): stored, listed, never sent.
    r = p3.post("/mail/drafts", json={
        "to": ["boss@example.com"], "subject": "周报草稿", "body": "本周完成了 A 和 B。",
    }, headers=h)
    assert r.status_code == 201, r.text
    draft_id = r.json()["id"]
    assert r.json()["status"] == "draft"
    drafts = p3.get("/mail/drafts", headers=h).json()
    assert [d["id"] for d in drafts] == [draft_id]
    assert p3.delete(f"/mail/drafts/{draft_id}", headers=h).status_code == 200
    assert p3.get("/mail/drafts", headers=h).json() == []

    # Via the task engine: mail.draft needs approval (L1); after
    # approval the draft really exists. mail.send is forbidden.
    p3.fake.plan = {
        "title": "起草邮件给老板",
        "steps": [{"action": "mail.draft", "target": "boss@example.com",
                   "params": {"to": ["boss@example.com"], "subject": "周报", "body": "草稿正文"},
                   "summary": "起草邮件"}],
    }
    r = p3.post("/tasks", json={"prompt": "给老板起草一封周报邮件"}, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "awaiting_approval"
    card = p3.get("/approvals", headers=h).json()[0]
    assert card["action"] == "mail.draft"
    assert card["risk_level"] == "L1"
    p3.post(f"/approvals/{card['id']}/approve", json={"scope": "once"}, headers=h)
    drafts = p3.get("/mail/drafts", headers=h).json()
    assert len(drafts) == 1 and drafts[0]["subject"] == "周报"

    p3.fake.plan = {
        "title": "发邮件",
        "steps": [{"action": "mail.send", "target": "boss@example.com",
                   "params": {"to": "boss@example.com"}, "summary": "发邮件"}],
    }
    r = p3.post("/tasks", json={"prompt": "发邮件给老板"}, headers=h)
    assert r.status_code == 503
    assert "forbidden" in r.json()["detail"]


def test_mail_isolation_and_revoke(p3):
    h_a = _auth(p3, email="a@example.com")
    h_b = _auth(p3, email="b@example.com")
    _connect_mail(p3, h_a)
    p3.post("/mail/drafts", json={"to": ["x@example.com"], "subject": "私密", "body": "别看"}, headers=h_a)
    assert p3.get("/mail/drafts", headers=h_b).json() == []
    assert p3.get("/mail/messages", headers=h_b).status_code == 503
    r = p3.post("/connectors/mail/revoke", json={}, headers=h_a)
    assert r.json()["status"] == "disconnected"
    assert p3.get("/mail/messages", headers=h_a).status_code == 503


# --- browser ------------------------------------------------------------

class _StubHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/robots.txt":
            body = b"User-agent: *\nDisallow: /private\n"
            self._send(200, "text/plain", body)
        elif self.path == "/private":
            self._send(200, "text/html", b"<html><head><title>Secret</title></head><body>do not index</body></html>")
        elif self.path == "/page":
            html = (
                "<html><head><title>测试页面</title><style>.x{color:red}</style></head>"
                "<body><script>var secret = 1;</script><h1>标题</h1>"
                "<p>第一段正文。</p><p>第二段正文。</p></body></html>"
            ).encode("utf-8")
            self._send(200, "text/html; charset=utf-8", html)
        else:
            self._send(404, "text/plain", b"not found")

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def stub_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_browser_fetch_extracts_text_not_scripts(p3, stub_server):
    h = _auth(p3)
    r = p3.post("/browser/fetch", json={"url": f"{stub_server}/page"}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["title"] == "测试页面"
    assert "第一段正文" in body["text"] and "第二段正文" in body["text"]
    assert "secret" not in body["text"] and ".x{color:red}" not in body["text"]
    assert body["truncated"] is False


def test_browser_robots_and_scheme_and_private_ip(p3, stub_server, monkeypatch):
    h = _auth(p3)
    # robots.txt disallows /private.
    r = p3.post("/browser/fetch", json={"url": f"{stub_server}/private"}, headers=h)
    assert r.status_code == 400, r.text
    assert "robots.txt" in r.json()["detail"]
    # Non-http scheme refused.
    r = p3.post("/browser/fetch", json={"url": "ftp://example.com/x"}, headers=h)
    assert r.status_code == 400
    # Private IP refused when the dev flag is off.
    monkeypatch.setattr(settings, "browser_allow_private", False)
    r = p3.post("/browser/fetch", json={"url": f"{stub_server}/page"}, headers=h)
    assert r.status_code == 400
    assert "non-public" in r.json()["detail"]
    # Unauthenticated fetch is rejected.
    assert p3.post("/browser/fetch", json={"url": f"{stub_server}/page"}).status_code == 401


def test_browser_fetch_via_rule_based_task(p3, stub_server):
    from app.openrouter import get_openrouter_client as _g

    # Rule-based planner: no model client, so the known page-fetch
    # scenario plans without a key (same pattern as test_phase2).
    app.dependency_overrides[_g] = lambda: None
    try:
        h = _auth(p3)
        p3.post("/connectors/browser/connect", json={}, headers=h)
        r = p3.post("/tasks", json={"prompt": f"抓取这个网页正文：{stub_server}/page"}, headers=h)
        assert r.status_code == 201, r.text
        assert r.json()["status"] == "done"
        step = r.json()["steps"][0]
        assert step["action"] == "browser.fetch"
        assert "第一段正文" in step["output"]["text"]
    finally:
        app.dependency_overrides[_g] = lambda: p3.fake


# --- memories -----------------------------------------------------------

def test_memory_crud_and_isolation(p3):
    h_a = _auth(p3, email="a@example.com")
    h_b = _auth(p3, email="b@example.com")
    r = p3.post("/memories", json={"content": "我喜欢喝美式咖啡", "kind": "preference"}, headers=h_a)
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    assert r.json()["source"] == "user"
    assert [m["id"] for m in p3.get("/memories", headers=h_a).json()] == [mid]
    assert p3.get("/memories", headers=h_b).json() == []
    # Edit.
    r = p3.patch(f"/memories/{mid}", json={"content": "我喜欢喝拿铁"}, headers=h_a)
    assert r.status_code == 200 and r.json()["content"] == "我喜欢喝拿铁"
    # B cannot delete A's memory; A can.
    assert p3.delete(f"/memories/{mid}", headers=h_b).status_code == 404
    assert p3.delete(f"/memories/{mid}", headers=h_a).status_code == 200
    assert p3.get("/memories", headers=h_a).json() == []
    # Invalid kind rejected.
    assert p3.post("/memories", json={"content": "x", "kind": "secret"}, headers=h_a).status_code == 422


def test_memory_retrieval_feeds_chat_context(p3):
    from app.openrouter import get_openrouter_client as _g

    fake_chat = FakeChatClient()
    app.dependency_overrides[_g] = lambda: fake_chat
    try:
        h = _auth(p3)
        p3.post("/memories", json={"content": "我喜欢喝美式咖啡，不加糖", "kind": "preference"}, headers=h)
        p3.post("/memories", json={"content": "我养了一只叫豆豆的猫", "kind": "fact"}, headers=h)
        r = p3.post("/conversations", json={}, headers=h)
        conv_id = r.json()["id"]
        r = p3.post(f"/conversations/{conv_id}/messages", json={"content": "我喜欢喝什么咖啡？"}, headers=h)
        assert r.status_code == 200, r.text
        assert fake_chat.stream_calls, "chat client was never called"
        context = fake_chat.stream_calls[0]["messages"]
        system_text = " ".join(m["content"] for m in context if m["role"] == "system")
        assert "美式咖啡" in system_text  # relevant memory included
        assert "豆豆" not in system_text  # irrelevant memory excluded
    finally:
        app.dependency_overrides[_g] = lambda: p3.fake


def test_approval_deny_memory_visible_but_not_in_context(p3):
    h = _auth(p3)
    # A remembered rejection (Phase 2 flow) is listed and deletable.
    from app.models import Memory

    db = p3.session_factory()
    try:
        from app.models import User

        user = db.query(User).filter(User.email == "dev@example.com").first()
        db.add(Memory(user_id=user.id, content='{"connector": "drive", "action": "drive.create_file", "target": "/x"}',
                      kind="approval_deny", source="approval_reject_remember"))
        db.commit()
    finally:
        db.close()
    rows = p3.get("/memories", headers=h).json()
    assert len(rows) == 1 and rows[0]["kind"] == "approval_deny"
    # ...but it is never fed into chat context (JSON control record).
    from app.memories import retrieve_relevant_memories

    db = p3.session_factory()
    try:
        from app.models import User

        user = db.query(User).filter(User.email == "dev@example.com").first()
        assert retrieve_relevant_memories(db, user.id, "drive create file") == []
    finally:
        db.close()
    assert p3.delete(f"/memories/{rows[0]['id']}", headers=h).status_code == 200


# --- schedules ----------------------------------------------------------

def _past(dt_str=None):
    return (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()


def test_schedule_interval_fires_and_creates_real_task(p3):
    from app.scheduler import run_due_schedules

    h = _auth(p3)
    p3.post("/connectors/todo/connect", json={}, headers=h)
    p3.post("/todos", json={"title": "买咖啡"}, headers=h)
    r = p3.post("/schedules", json={
        "prompt": "汇总待办", "schedule_type": "interval",
        "interval_seconds": 3600, "next_run_at": _past(),
    }, headers=h)
    assert r.status_code == 201, r.text
    sched = r.json()
    db = p3.session_factory()
    try:
        from app.models import Schedule

        row = db.query(Schedule).filter(Schedule.id == sched["id"]).first()
        results = asyncio.run(run_due_schedules(db, None))
    finally:
        db.close()
    assert results == [{"schedule_id": sched["id"], "fired": True, "task_id": results[0]["task_id"]}]
    task_id = results[0]["task_id"]
    task = p3.get(f"/tasks/{task_id}", headers=h).json()
    assert task["title"] == "汇总待办" and task["status"] == "done"
    # Schedule advanced by one interval and recorded the run.
    updated = p3.get(f"/schedules/{sched['id']}", headers=h).json()
    assert updated["last_task_id"] == task_id
    assert updated["last_run_at"] is not None
    assert updated["enabled"] is True
    assert updated["next_run_at"] > sched["next_run_at"]


def test_schedule_once_disables_and_daily_advances_a_day(p3):
    from app.scheduler import run_due_schedules

    h = _auth(p3)
    p3.post("/connectors/todo/connect", json={}, headers=h)
    once = p3.post("/schedules", json={
        "prompt": "汇总待办", "schedule_type": "once", "next_run_at": _past(),
    }, headers=h).json()
    daily = p3.post("/schedules", json={
        "prompt": "汇总待办", "schedule_type": "daily", "time_of_day": "09:00",
        "next_run_at": _past(),
    }, headers=h).json()
    db = p3.session_factory()
    try:
        asyncio.run(run_due_schedules(db, None))
    finally:
        db.close()
    once_after = p3.get(f"/schedules/{once['id']}", headers=h).json()
    assert once_after["enabled"] is False  # one-off never fires twice
    daily_after = p3.get(f"/schedules/{daily['id']}", headers=h).json()
    assert daily_after["enabled"] is True
    nxt = datetime.fromisoformat(daily_after["next_run_at"])
    prev = datetime.fromisoformat(daily["next_run_at"])
    assert (nxt - prev).total_seconds() == pytest.approx(86400)
    # Second poll fires nothing (both schedules are in the future now).
    db = p3.session_factory()
    try:
        assert asyncio.run(run_due_schedules(db, None)) == []
    finally:
        db.close()


def test_schedule_unplannable_prompt_defers_not_loops(p3):
    from app.scheduler import run_due_schedules

    h = _auth(p3)
    sched = p3.post("/schedules", json={
        "prompt": "帮我订一张去火星的票", "schedule_type": "interval",
        "interval_seconds": 3600, "next_run_at": _past(),
    }, headers=h).json()
    db = p3.session_factory()
    try:
        results = asyncio.run(run_due_schedules(db, None))
    finally:
        db.close()
    assert results[0]["fired"] is False
    after = p3.get(f"/schedules/{sched['id']}", headers=h).json()
    assert after["enabled"] is True  # still enabled, deferred one hour
    assert after["last_task_id"] is None
    assert datetime.fromisoformat(after["next_run_at"]) > datetime.now(timezone.utc)


def test_schedule_run_now_and_delete_and_isolation(p3):
    h_a = _auth(p3, email="a@example.com")
    h_b = _auth(p3, email="b@example.com")
    p3.post("/connectors/todo/connect", json={}, headers=h_a)
    # run-now goes through the planner; give the fake planner the
    # todo-summary plan so the model path plans it.
    p3.fake.plan = {
        "title": "汇总待办",
        "steps": [{"action": "todo.list", "target": "待办列表", "params": {}, "summary": "读取全部待办"}],
    }
    sched = p3.post("/schedules", json={
        "prompt": "汇总待办", "schedule_type": "once",
        "next_run_at": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
    }, headers=h_a).json()
    assert p3.get("/schedules", headers=h_b).json() == []
    assert p3.post(f"/schedules/{sched['id']}/run-now", json={}, headers=h_b).status_code == 404
    r = p3.post(f"/schedules/{sched['id']}/run-now", json={}, headers=h_a)
    assert r.status_code == 200, r.text
    assert r.json()["last_task_id"] is not None
    assert r.json()["enabled"] is False  # once -> disabled after firing
    assert p3.delete(f"/schedules/{sched['id']}", headers=h_a).status_code == 200
    assert p3.get("/schedules", headers=h_a).json() == []
    # Validation: daily needs a time, interval needs seconds.
    assert p3.post("/schedules", json={"prompt": "x", "schedule_type": "daily"}, headers=h_a).status_code == 422
    assert p3.post("/schedules", json={"prompt": "x", "schedule_type": "interval"}, headers=h_a).status_code == 422


def test_connectors_mail_browser_now_implemented(p3):
    h = _auth(p3)
    by_type = {c["type"]: c for c in p3.get("/connectors", headers=h).json()}
    assert set(by_type) == {"calendar", "drive", "mail", "todo", "browser", "notes"}
    assert by_type["notes"]["status"] == "disconnected"
    r = p3.post("/connectors/notes/connect", json={}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "connected"
    r = p3.post("/connectors/browser/connect", json={}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "connected"
    # Mail connect without config is a clear 503, not a fake connection.
    assert p3.post("/connectors/mail/connect", json={}, headers=h).status_code == 503
