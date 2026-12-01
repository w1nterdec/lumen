"""Task queue — Phase 2 (plan p6).

The queue is a plain Redis list (``RPUSH`` by the API, ``BLPOP`` by
the worker) using the ``redis`` package that is already a dependency —
no extra queue library is introduced for a single-developer project.
If Redis is unreachable the API runs the task synchronously in
process instead of pretending it was queued; the worker logs the
same and idles. Either way the task's state machine (engine.py) is
the single source of truth, so a task is never lost or double-run:
the worker re-reads the task row and only picks up ``queued`` tasks.
"""
import logging

from .config import settings

logger = logging.getLogger(__name__)


def enqueue_task(task_id: str) -> bool:
    """Try to hand the task to the worker via Redis. False = queued nowhere."""
    try:
        import redis

        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
        client.rpush(settings.task_queue_name, task_id)
        client.close()
        return True
    except Exception as exc:  # Redis down — caller falls back to in-process run
        logger.warning("redis enqueue failed (%s); task %s will run in-process", exc, task_id)
        return False
