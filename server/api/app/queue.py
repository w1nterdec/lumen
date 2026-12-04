"""Task queue — Phase 2 (plan p6), pooled in Phase 5.

The queue is a plain Redis list (``RPUSH`` by the API, ``BLPOP`` by
the worker) using the ``redis`` package that is already a dependency —
no extra queue library is introduced for a single-developer project.
If Redis is unreachable the API runs the task synchronously in
process instead of pretending it was queued; the worker logs the
same and idles. Either way the task's state machine (engine.py) is
the single source of truth, so a task is never lost or double-run:
the worker re-reads the task row and only picks up ``queued`` tasks.

Two things were wrong with the first version and are fixed here:

* ``Redis.from_url`` was called on **every** enqueue, which builds a
  fresh connection pool and does a TCP handshake per task. The client
  is now a process-wide singleton with a bounded pool.
* When Redis was down, every enqueue paid the 2s connect timeout
  before falling back to in-process execution. A short circuit
  breaker now fails fast for 30s after the first failure, so a
  Redis-less deployment keeps its old latency instead of 2s per task.
"""
import logging
import time

from .config import settings

logger = logging.getLogger(__name__)

_client = None
_down_until = 0.0
_BREAKER_SECONDS = 30.0


def _get_client():
    """Process-wide Redis client (its ConnectionPool is reused)."""
    global _client
    if _client is None:
        import redis

        _client = redis.Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=2,
            socket_timeout=2,
            health_check_interval=30,
            max_connections=16,
        )
    return _client


def ping_redis() -> dict:
    """Health probe for /health. Reuses the pooled client instead of
    opening a new connection per probe (a monitor every 5s used to
    create and tear down a connection each time)."""
    try:
        _get_client().ping()
        return {"status": "ok"}
    except Exception as exc:  # noqa: BLE001 — health must report, not raise
        return {"status": "unavailable", "detail": str(exc)[:200]}


def enqueue_task(task_id: str) -> bool:
    """Try to hand the task to the worker via Redis. False = queued nowhere."""
    global _down_until
    now = time.monotonic()
    if now < _down_until:
        # Breaker open: fail fast instead of paying a connect timeout.
        return False
    try:
        _get_client().rpush(settings.task_queue_name, task_id)
        return True
    except Exception as exc:  # Redis down — caller falls back to in-process run
        _down_until = now + _BREAKER_SECONDS
        logger.warning(
            "redis enqueue failed (%s); pausing queue for %.0fs, task %s runs in-process",
            exc,
            _BREAKER_SECONDS,
            task_id,
        )
        return False


def close_queue() -> None:
    """Release the pooled connections (called on app shutdown)."""
    global _client
    if _client is not None:
        try:
            _client.close()
        except Exception:
            pass
        _client = None
