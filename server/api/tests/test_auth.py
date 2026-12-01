from conftest import register


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    # Phase 4: /health reports real dependency checks. Redis is down
    # in this sandbox, so "degraded" is the honest answer — the DB
    # check is what must be ok.
    assert data["status"] in ("ok", "degraded")
    assert data["checks"]["database"]["status"] == "ok"
    assert data["version"] == "0.5.0" and data["phase"] == 4


def test_register_login_refresh_me(client):
    r = register(client)
    assert r.status_code == 201, r.text
    tokens = r.json()
    assert tokens["access_token"] and tokens["refresh_token"]

    r = client.post("/auth/login", json={"email": "dev@example.com", "password": "dev-password-123"})
    assert r.status_code == 200, r.text
    access = r.json()["access_token"]
    refresh = r.json()["refresh_token"]

    r = client.get("/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert r.status_code == 200, r.text
    assert r.json()["email"] == "dev@example.com"

    r = client.post("/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 200, r.text
    assert r.json()["access_token"] != access


def test_register_duplicate_rejected(client):
    assert register(client).status_code == 201
    assert register(client).status_code == 409


def test_login_wrong_password_rejected(client):
    register(client)
    r = client.post("/auth/login", json={"email": "dev@example.com", "password": "wrong-password"})
    assert r.status_code == 401


def test_me_without_token_rejected(client):
    assert client.get("/auth/me").status_code == 401


def test_me_with_bad_token_rejected(client):
    r = client.get("/auth/me", headers={"Authorization": "Bearer not-a-token"})
    assert r.status_code == 401


def test_refresh_with_access_token_rejected(client):
    """An access token must not work as a refresh token (type confusion)."""
    tokens = register(client).json()
    r = client.post("/auth/refresh", json={"refresh_token": tokens["access_token"]})
    assert r.status_code == 401
