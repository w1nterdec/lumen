"""本次硬化改动的回归测试。

覆盖：UTC 计费日、用量自增（不丢更新）、限流、refresh token 吊销、drive 配额统计。
并发（任务双跑）无法在单进程 SQLite 上稳定复现，靠 engine 里的原子 UPDATE 保证，
这里只测可见行为。
"""
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import ratelimit, revocation
from app.database import Base
from app.models import File
from app.connectors import _user_bytes_used
from app.security import REFRESH, create_refresh_token, decode_token
from app.usage import record_usage, utc_day


@pytest.fixture()
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'hardening.db'}",
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    s = Session()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


class FakeRedis:
    """够用的内存版：计数、TTL、集合。"""

    def __init__(self):
        self.kv: dict = {}
        self.sets: dict = {}

    def incr(self, key):
        self.kv[key] = int(self.kv.get(key, 0)) + 1
        return self.kv[key]

    def expire(self, key, ttl):
        return True

    def setex(self, key, ttl, value):
        self.kv[key] = value
        return True

    def exists(self, key):
        return 1 if key in self.kv else 0

    def get(self, key):
        return self.kv.get(key)

    def delete(self, *keys):
        n = 0
        for k in keys:
            if k in self.kv:
                del self.kv[k]
                n += 1
        return n

    def sadd(self, key, value):
        self.sets.setdefault(key, set()).add(value)
        return 1

    def srem(self, key, value):
        self.sets.get(key, set()).discard(value)
        return 1

    def smembers(self, key):
        return set(self.sets.get(key, set()))


# ---------- 计费日 ----------

def test_utc_day_is_utc_not_local():
    assert utc_day() == datetime.now(timezone.utc).date().isoformat()


# ---------- 用量自增 ----------

def test_record_usage_accumulates_without_losing_updates(db):
    first = record_usage(db, "u1", "gpt-test", "chat", prompt_tokens=10, completion_tokens=5)
    second = record_usage(db, "u1", "gpt-test", "chat", prompt_tokens=7, completion_tokens=3)

    assert first.id == second.id, "同一 (user,date,model,kind) 必须是一行"
    assert second.calls == 2
    assert second.tokens_in == 17
    assert second.tokens_out == 8


def test_record_usage_separates_models_and_kinds(db):
    record_usage(db, "u1", "m1", "chat", prompt_tokens=1)
    record_usage(db, "u1", "m2", "chat", prompt_tokens=1)
    record_usage(db, "u1", "m1", "plan", prompt_tokens=1)
    rows = db.query(File).all()  # 只是触发 session 往返；下面用原表统计
    assert rows == []
    from app.models import UsageRecord
    assert db.query(UsageRecord).count() == 3


# ---------- 限流 ----------

def test_rate_limit_blocks_after_limit(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(ratelimit, "_get_client", lambda: fake)

    for _ in range(3):
        ratelimit.hit("login", "1.2.3.4", limit=3, window=60)

    with pytest.raises(HTTPException) as exc:
        ratelimit.hit("login", "1.2.3.4", limit=3, window=60)
    assert exc.value.status_code == 429


def test_rate_limit_disabled_when_limit_zero(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(ratelimit, "_get_client", lambda: fake)
    for _ in range(50):
        ratelimit.hit("login", "1.2.3.4", limit=0, window=60)  # 不抛


def test_rate_limit_fails_open_when_redis_down(monkeypatch):
    def boom():
        raise RuntimeError("redis down")

    monkeypatch.setattr(ratelimit, "_get_client", boom)
    ratelimit.hit("login", "1.2.3.4", limit=1, window=60)  # 不该炸


# ---------- refresh token 吊销 ----------

def test_refresh_token_is_registered_and_revocable(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(revocation, "_client", lambda: fake)

    token = create_refresh_token("user-1")
    payload = decode_token(token, REFRESH)
    jti = payload["jti"]

    assert revocation.is_active(jti) is True, "签发的 refresh token 必须在册"

    revocation.forget(jti)
    assert revocation.is_active(jti) is False, "作废后必须查不到"


def test_forget_all_clears_every_token_of_a_user(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(revocation, "_client", lambda: fake)

    jtis = [decode_token(create_refresh_token("user-2"), REFRESH)["jti"] for _ in range(3)]
    assert all(revocation.is_active(j) for j in jtis)

    removed = revocation.forget_all("user-2")
    assert removed == 3
    assert not any(revocation.is_active(j) for j in jtis)


def test_is_active_returns_none_when_redis_unavailable(monkeypatch):
    def boom():
        raise RuntimeError("redis down")

    monkeypatch.setattr(revocation, "_client", boom)
    assert revocation.is_active("whatever") is None


# ---------- drive 配额统计 ----------

def test_user_bytes_used_sums_all_files_including_trashed(db):
    db.add_all([
        File(user_id="u1", name="a.txt", size_bytes=100, storage_path="/tmp/a", source="test"),
        File(user_id="u1", name="b.txt", size_bytes=200, storage_path="/tmp/b", source="test",
             deleted_at=datetime.now(timezone.utc)),
        File(user_id="u2", name="c.txt", size_bytes=999, storage_path="/tmp/c", source="test"),
    ])
    db.commit()
    assert _user_bytes_used(db, "u1") == 300, "回收站里的文件仍占磁盘，必须计入"