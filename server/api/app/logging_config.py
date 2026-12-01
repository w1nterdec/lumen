"""Structured JSON logging (Phase 4, plan p11).

One JSON object per line, on stdout, for both the API and the worker
— so a log aggregator (or plain ``grep``/``jq``) can filter by level,
logger and message without parsing free text. No third-party
monitoring service is used; the deployment only needs to keep the
stdout stream (Docker: ``docker compose logs``).

Fields: ts (UTC ISO), level, logger, message, plus any extra keys
passed via ``logger.info(msg, extra={...})`` (e.g. user_id, task_id).
Sensitive values (tokens, passwords, API keys) must never be logged;
call sites are responsible for that — this formatter only renders
what it is given.
"""
import json
import logging
import logging.config
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("user_id", "task_id", "request_id", "connector", "action", "result"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


LOGGING_CONFIG = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": JsonFormatter}},
    "handlers": {
        "stdout": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "json",
        }
    },
    "root": {"level": "INFO", "handlers": ["stdout"]},
    # Keep uvicorn's access/error logs on the same JSON stream.
    "loggers": {
        "uvicorn": {"level": "INFO", "handlers": ["stdout"], "propagate": False},
        "uvicorn.error": {"level": "INFO", "handlers": ["stdout"], "propagate": False},
        "uvicorn.access": {"level": "INFO", "handlers": ["stdout"], "propagate": False},
    },
}


def configure_logging() -> None:
    logging.config.dictConfig(LOGGING_CONFIG)
