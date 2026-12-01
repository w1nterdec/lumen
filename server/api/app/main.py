"""Lumen API — FastAPI entrypoint (Phase 4).

Phase 4 surface: /health (with DB/Redis checks), /auth/*,
/conversations/* (SSE chat), /usage, /me/usage (plan + quota),
/me/export, DELETE /me (account deletion), /tasks/* (task engine +
state machine), /approvals/* (L0–L3 approval cards), /connectors/*,
/drive/*, /todos/*, /calendar/*, /mail/* (read + draft only, never
send), /browser/* (public-page text extraction), /memories/*
(long-term memory management), /schedules/* (scheduled tasks),
/notes/* (local markdown notes — the last connector).
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .logging_config import configure_logging
from .routers import (
    account, approvals, auth, browser, calendar, chat, connectors,
    email_code, files, health, mail, memories, notes, schedules,
    tasks, todos, usage,
)

configure_logging()
logger = logging.getLogger("lumen.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("lumen api starting (phase 4)")
    yield
    logger.info("lumen api stopping")


app = FastAPI(title="Lumen API", version="0.5.0", lifespan=lifespan)

# CORS：Web（同域部署时其实用不到）与 Capacitor APK（origin 为 https://localhost / capacitor://localhost）
# 必须显式列出，默认只放行本地壳与开发端口。
from .config import settings as _settings  # noqa: E402

_cors = [o.strip() for o in (_settings.cors_origins or "").split(",") if o.strip()]
if _cors:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["*"],
    )

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(email_code.router)
app.include_router(account.router)
app.include_router(chat.router)
app.include_router(usage.router)
app.include_router(tasks.router)
app.include_router(approvals.router)
app.include_router(connectors.router)
app.include_router(files.router)
app.include_router(todos.router)
app.include_router(calendar.router)
app.include_router(mail.router)
app.include_router(browser.router)
app.include_router(memories.router)
app.include_router(schedules.router)
app.include_router(notes.router)


@app.get("/")
def root():
    return {"service": "lumen-api", "version": "0.5.0", "docs": "/docs"}
