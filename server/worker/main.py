"""Lumen worker — Phase 4 (plan p6/p11).

Pops task ids off the Redis list (see app/queue.py) and runs them
through the same engine the API uses, so a task runs exactly once
and resumes from its last checkpoint after a crash. If Redis is
unreachable the worker logs a warning and retries — the API falls
back to running tasks in-process in that case, so work is not lost.

Phase 3: the worker also polls due schedules (every
``scheduler_poll_seconds``) and fires them through app/scheduler.py
— firing creates a real task via the planner + engine, so approval
gates still apply.

Phase 4: logs are structured JSON (app/logging_config.py), one
object per line on stdout — the same format as the API, so both
services can be tailed and filtered the same way.
"""
import asyncio
import logging
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.logging_config import configure_logging

configure_logging()
logger = logging.getLogger("lumen.worker")


def _check_schedules() -> None:
    """Fire any due schedules. Failures are logged, never fatal."""
    try:
        from app.config import settings
        from app.database import SessionLocal
        from app.feed import generate_daily_digests
        from app.openrouter import get_openrouter_client
        from app.scheduler import run_due_schedules

        db = SessionLocal()
        try:
            results = asyncio.run(run_due_schedules(db, get_openrouter_client()))
            for r in results:
                logger.info("schedule %s fired=%s task=%s", r["schedule_id"], r["fired"], r["task_id"])
            # Muse alignment: the daily digest feed card is generated in
            # the same poll — idempotent per user per day.
            created = generate_daily_digests(db)
            if created:
                logger.info("daily digest feed cards created: %s", created)
        finally:
            db.close()
    except Exception as exc:  # a schedule check must never kill the worker
        logger.exception("schedule check failed: %s", exc)


def main() -> None:
    from app.config import settings
    from app.database import SessionLocal
    from app.engine import run_task

    redis_url = settings.redis_url
    queue = settings.task_queue_name
    logger.info("lumen worker (Phase 3) starting — queue %s on %s", queue, redis_url)
    last_schedule_check = 0.0
    while True:
        # Schedules are checked here, not only inside the Redis loop:
        # with Redis down the worker still fires due schedules (the
        # fired task then runs in-process via the scheduler fallback).
        now = time.monotonic()
        if now - last_schedule_check >= settings.scheduler_poll_seconds:
            last_schedule_check = now
            _check_schedules()
        try:
            import redis

            client = redis.Redis.from_url(redis_url, socket_connect_timeout=5)
            client.ping()
            logger.info("connected to redis at %s", redis_url)
            while True:
                item = client.blpop(queue, timeout=5)
                if item is None:
                    continue
                task_id = item[1].decode("utf-8")
                logger.info("picked up task %s", task_id)
                db = SessionLocal()
                try:
                    task = run_task(db, task_id)
                    logger.info("task %s finished as %s", task_id, task.status.value)
                except Exception as exc:  # never kill the worker loop
                    logger.exception("task %s failed in worker: %s", task_id, exc)
                finally:
                    db.close()
        except Exception as exc:
            logger.warning("redis not reachable (%s); retrying in 10s", exc)
            time.sleep(10)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
