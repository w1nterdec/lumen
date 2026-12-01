"""Query-shape benchmark for the hot endpoints (Phase 5).

Run it against two checkouts to compare revisions:

    DATABASE_URL=sqlite:////tmp/bench.db .venv/Scripts/python.exe scripts/bench_queries.py

It seeds a scratch database (default 60 conversations × 40 messages,
one conversation with 800 messages), then reports, per operation:

* ``queries``  — SQL statements executed (the thing that used to scale
  with the number of conversations: N+1);
* ``rows``     — ORM rows materialised;
* ``median_ms``— median wall time over ``--repeat`` runs.

Everything runs in-process against the ORM, so the numbers are about
query shape, not network. No test data is written outside the temp
database.
"""
from __future__ import annotations

import argparse
import inspect
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

REPO_API = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--conversations", type=int, default=60)
    ap.add_argument("--messages", type=int, default=40)
    ap.add_argument("--repeat", type=int, default=5)
    args = ap.parse_args()

    tmpdir = tempfile.mkdtemp(prefix="lumen-bench-")
    db_path = os.path.join(tmpdir, "bench.db")
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    os.environ.setdefault("JWT_SECRET", "bench")

    sys.path.insert(0, str(REPO_API))

    from sqlalchemy import event  # noqa: E402

    from app.database import Base, SessionLocal, engine  # noqa: E402
    from app.models import Conversation, Message, Task, TaskStep, User  # noqa: E402

    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    user = User(email="bench@example.com", password_hash="x", nickname="bench")
    db.add(user)
    db.commit()
    db.refresh(user)

    # --- seed ---
    convs = []
    for i in range(args.conversations):
        c = Conversation(user_id=user.id, title=f"会话 {i}")
        db.add(c)
        convs.append(c)
    db.commit()
    for c in convs:
        for j in range(args.messages):
            db.add(
                Message(
                    conversation_id=c.id,
                    user_id=user.id,
                    role="user" if j % 2 == 0 else "assistant",
                    content="测试消息内容 " * 8,
                )
            )
    db.commit()

    # one long conversation to exercise context assembly
    long_conv = Conversation(user_id=user.id, title="长会话")
    db.add(long_conv)
    db.commit()
    for j in range(800):
        db.add(
            Message(
                conversation_id=long_conv.id,
                user_id=user.id,
                role="user" if j % 2 == 0 else "assistant",
                content="长会话内容 " * 10,
            )
        )
    task = Task(user_id=user.id, title="任务", status="done")
    db.add(task)
    db.commit()
    for j in range(12):
        db.add(TaskStep(task_id=task.id, user_id=user.id, seq=j, kind="read", idempotency_key=f"k{j}"))
    db.commit()

    # --- instrumentation ---
    stats = {"q": 0, "rows": 0}

    def _before(conn, cursor, statement, parameters, context, executemany):
        stats["q"] += 1

    def _rows(conn, cursor, statement, parameters, context, executemany):
        if not executemany and cursor.description is not None:
            stats["rows"] += max(0, cursor.rowcount)

    event.listen(engine, "before_cursor_execute", _before)
    event.listen(engine, "after_cursor_execute", _rows)

    from app.context import build_context_messages  # noqa: E402
    from app.routers.account import export_me  # noqa: E402
    from app.routers.chat import get_conversation, list_conversations  # noqa: E402
    from app.routers.tasks import list_tasks  # noqa: E402

    def measure(label, fn):
        times = []
        stats["q"] = 0
        stats["rows"] = 0
        result = None
        # warm-up so the first-run import/lazy load is not counted
        fn()
        for _ in range(args.repeat):
            stats["q"] = 0
            stats["rows"] = 0
            t0 = time.perf_counter()
            result = fn()
            times.append((time.perf_counter() - t0) * 1000)
        return {
            "op": label,
            "queries": stats["q"],
            "rows": stats["rows"],
            "median_ms": round(statistics.median(times), 2),
            "items": len(result) if isinstance(result, list) else None,
        }

    def call_list_conversations():
        # 兼容未加分页参数的旧版本（用于 A/B 对比）
        if "limit" in inspect.signature(list_conversations).parameters:
            return list_conversations(current_user=user, db=db, limit=100, offset=0)
        return list_conversations(current_user=user, db=db)

    def call_list_tasks():
        if "limit" in inspect.signature(list_tasks).parameters:
            return list_tasks(current_user=user, db=db, limit=100, offset=0)
        return list_tasks(current_user=user, db=db)

    out = [
        measure("list_conversations", call_list_conversations),
        measure("get_conversation(40 msgs)", lambda: get_conversation(conv_id=convs[0].id, current_user=user, db=db)),
        measure("build_context(long 800)", lambda: build_context_messages(db, long_conv)),
        measure("list_tasks", call_list_tasks),
        measure("export_me", lambda: export_me(current_user=user, db=db)),
    ]

    print(json.dumps({"seed": {"conversations": args.conversations, "messages": args.messages}, "results": out}, ensure_ascii=False, indent=2))
    db.close()
    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
