"""Phase 1 chat tests — mocked OpenRouter, real DB + HTTP stack.

No network, no API key, no fake replies from the app itself: the fake
client below stands in for OpenRouter, and every assertion is about
what the API persisted or streamed.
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
from app.deps import get_session_factory
from app.main import app
from app.openrouter import ChatUsage, get_openrouter_client

from conftest import register


class FakeOpenRouterClient:
    """Stands in for OpenRouter: streams a fixed reply, records calls."""

    def __init__(self, reply="Hello from the fake model.", fail=False):
        self.reply = reply
        self.fail = fail
        self.stream_calls = []
        self.summary_calls = []

    async def stream_chat(self, model, messages):
        self.stream_calls.append({"model": model, "messages": messages})
        if self.fail:
            raise RuntimeError("fake upstream failure")
        for chunk in ["Hello ", "from the ", "fake model."]:
            yield chunk, None
        yield "", ChatUsage(prompt_tokens=10, completion_tokens=5)

    async def chat_complete(self, model, messages):
        self.summary_calls.append({"model": model, "messages": messages})
        return "摘要：测试摘要。", ChatUsage(prompt_tokens=20, completion_tokens=8)


@pytest.fixture()
def chat_client(tmp_path, monkeypatch):
    """TestClient with a fake OpenRouter client and a per-test DB."""
    monkeypatch.setattr(settings, "chat_context_char_threshold", 12000)
    fake = FakeOpenRouterClient()
    db_path = tmp_path / "chat.db"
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
        yield c
    app.dependency_overrides.clear()
    engine.dispose()


def _auth_headers(client, email="dev@example.com"):
    register(client, email=email)
    r = client.post("/auth/login", json={"email": email, "password": "dev-password-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _sse_events(text):
    events = []
    for line in text.splitlines():
        if line.startswith("data:"):
            events.append(json.loads(line[5:].strip()))
    return events


def _new_conversation(client, headers):
    r = client.post("/conversations", json={}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_no_api_key_returns_503_not_fake_reply(client):
    """Without OPENROUTER_API_KEY the endpoint must say so, not invent text."""
    headers = _auth_headers(client)
    r = client.post("/conversations", json={}, headers=headers)
    conv_id = r.json()["id"]
    r = client.post(f"/conversations/{conv_id}/messages", json={"content": "hi"}, headers=headers)
    assert r.status_code == 503
    assert "OPENROUTER_API_KEY" in r.json()["detail"]


def test_streaming_chat_persists_messages_and_usage(chat_client):
    headers = _auth_headers(chat_client)
    conv_id = _new_conversation(chat_client, headers)
    r = chat_client.post(
        f"/conversations/{conv_id}/messages", json={"content": "你好"}, headers=headers
    )
    assert r.status_code == 200, r.text
    events = _sse_events(r.text)
    deltas = "".join(e["content"] for e in events if e["type"] == "delta")
    assert deltas == "Hello from the fake model."
    done = [e for e in events if e["type"] == "done"]
    assert len(done) == 1
    assert done[0]["usage"] == {"prompt_tokens": 10, "completion_tokens": 5}

    # History: user + assistant messages both persisted.
    r = chat_client.get(f"/conversations/{conv_id}", headers=headers)
    assert r.status_code == 200
    msgs = r.json()["messages"]
    assert [(m["role"], m["content"]) for m in msgs] == [
        ("user", "你好"),
        ("assistant", "Hello from the fake model."),
    ]

    # Usage metered from the real (fake) API usage object.
    r = chat_client.get("/usage", headers=headers)
    assert r.status_code == 200
    assert r.json()["total_calls"] == 1
    assert r.json()["total_tokens_in"] == 10
    assert r.json()["total_tokens_out"] == 5


def test_user_isolation(chat_client):
    headers_a = _auth_headers(chat_client, email="a@example.com")
    headers_b = _auth_headers(chat_client, email="b@example.com")
    conv_id = _new_conversation(chat_client, headers_a)
    assert chat_client.get(f"/conversations/{conv_id}", headers=headers_b).status_code == 404
    assert (
        chat_client.post(
            f"/conversations/{conv_id}/messages", json={"content": "hi"}, headers=headers_b
        ).status_code
        == 404
    )
    # B's own list is empty; B's usage is zero (no fake numbers).
    assert chat_client.get("/conversations", headers=headers_b).json() == []
    assert chat_client.get("/usage", headers=headers_b).json()["total_calls"] == 0


def test_history_resume_after_disconnect(chat_client):
    """GET returns the full history, so a client can re-read after a drop."""
    headers = _auth_headers(chat_client)
    conv_id = _new_conversation(chat_client, headers)
    for text in ["第一句", "第二句"]:
        r = chat_client.post(
            f"/conversations/{conv_id}/messages", json={"content": text}, headers=headers
        )
        assert r.status_code == 200
    r = chat_client.get(f"/conversations/{conv_id}", headers=headers)
    msgs = r.json()["messages"]
    assert len(msgs) == 4  # 2 user + 2 assistant
    assert [m["content"] for m in msgs if m["role"] == "user"] == ["第一句", "第二句"]


def test_summarisation_trigger_keeps_messages(chat_client, monkeypatch):
    """Long conversation -> summary written, stored messages NOT deleted."""
    monkeypatch.setattr(settings, "chat_context_char_threshold", 50)
    monkeypatch.setattr(settings, "chat_summary_keep_messages", 2)
    headers = _auth_headers(chat_client)
    conv_id = _new_conversation(chat_client, headers)
    for i in range(3):
        r = chat_client.post(
            f"/conversations/{conv_id}/messages",
            json={"content": f"这是一条比较长的测试消息第 {i} 条，足够触发摘要阈值。"},
            headers=headers,
        )
        assert r.status_code == 200, r.text
    assert len(chat_client.fake.summary_calls) >= 1
    r = chat_client.get(f"/conversations/{conv_id}", headers=headers)
    body = r.json()
    assert body["summary"] is not None and "测试摘要" in body["summary"]
    assert body["message_count"] == 6  # all messages still stored
    # The summary call itself was metered (kind=summary).
    r = chat_client.get("/usage", headers=headers)
    kinds = {row["kind"] for row in r.json()["rows"]}
    assert "summary" in kinds and "chat" in kinds


def test_model_failure_yields_error_event_and_no_fake_message(chat_client):
    chat_client.fake.fail = True
    headers = _auth_headers(chat_client)
    conv_id = _new_conversation(chat_client, headers)
    r = chat_client.post(
        f"/conversations/{conv_id}/messages", json={"content": "你好"}, headers=headers
    )
    assert r.status_code == 200
    events = _sse_events(r.text)
    assert any(e["type"] == "error" for e in events)
    assert not any(e["type"] == "done" for e in events)
    r = chat_client.get(f"/conversations/{conv_id}", headers=headers)
    msgs = r.json()["messages"]
    assert len(msgs) == 1 and msgs[0]["role"] == "user"  # no fake assistant reply
