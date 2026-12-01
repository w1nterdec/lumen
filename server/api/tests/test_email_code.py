"""Phase 1 email-code login tests.

The SMTP transport is monkeypatched — no real mail is sent. What is
tested: the 503 gate when no provider is configured, the full
request -> verify flow with a captured code, wrong-code rejection,
and single-use (a used code cannot be replayed).
"""
import pytest

from app import emailer
from app.config import settings

from conftest import register


@pytest.fixture()
def smtp_configured(client, monkeypatch):
    """Pretend an SMTP provider exists; capture sent codes instead of mailing."""
    sent = {}
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_user", "noreply@example.com")
    monkeypatch.setattr(settings, "smtp_password", "secret")
    monkeypatch.setattr(settings, "smtp_from", "noreply@example.com")

    def fake_deliver(to_email, subject, body):
        sent["to"] = to_email
        sent["code"] = body.split("：", 1)[1].split("\n")[0].strip()

    monkeypatch.setattr(emailer, "_deliver", fake_deliver)
    return sent


def test_request_without_smtp_returns_503(client):
    register(client)
    r = client.post("/auth/email-code/request", json={"email": "dev@example.com"})
    assert r.status_code == 503
    assert "SMTP" in r.json()["detail"]


def test_request_for_unknown_email_returns_404(client, smtp_configured):
    r = client.post("/auth/email-code/request", json={"email": "ghost@example.com"})
    assert r.status_code == 404


def test_full_code_login_flow(client, smtp_configured):
    register(client)
    r = client.post("/auth/email-code/request", json={"email": "dev@example.com"})
    assert r.status_code == 200, r.text
    assert r.json()["sent"] is True
    assert smtp_configured["to"] == "dev@example.com"
    code = smtp_configured["code"]
    assert len(code) == 6 and code.isdigit()

    r = client.post(
        "/auth/email-code/verify", json={"email": "dev@example.com", "code": code}
    )
    assert r.status_code == 200, r.text
    assert r.json()["access_token"] and r.json()["refresh_token"]

    # Single-use: the same code cannot be replayed.
    r = client.post(
        "/auth/email-code/verify", json={"email": "dev@example.com", "code": code}
    )
    assert r.status_code == 401


def test_wrong_code_rejected(client, smtp_configured, monkeypatch):
    register(client)
    # Skip the 60s cooldown by requesting once only.
    client.post("/auth/email-code/request", json={"email": "dev@example.com"})
    real = smtp_configured["code"]
    wrong = "000000" if real != "000000" else "111111"
    r = client.post(
        "/auth/email-code/verify", json={"email": "dev@example.com", "code": wrong}
    )
    assert r.status_code == 401
    # The real code still works after one wrong attempt.
    r = client.post(
        "/auth/email-code/verify", json={"email": "dev@example.com", "code": real}
    )
    assert r.status_code == 200
