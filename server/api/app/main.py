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

from .compression import JsonGZipMiddleware
from .config import settings
from .logging_config import configure_logging
from .queue import close_queue
from .routers import (
    account, approvals, auth, browser, calendar, chat, connectors,
    email_code, feed, files, goals, health, ideas, mail, memories,
    notes, schedules, tasks, todos, usage,
)

configure_logging()
logger = logging.getLogger("lumen.api")


def _validate_production_config() -> None:
    """生产环境启动即校验，别等到「凭据解不开」才发现。

    CREDENTIALS_FERNET_KEY 缺失时 crypto.py 会在运行时生成一个 dev-only
    key：能写能读，但**重启后就再也解不开**已存进库里的 IMAP 密码等凭据，
    而且不会报错，直到用户连不上邮箱。这种错误必须在启动阶段炸掉。
    """
    if not settings.is_production:
        return
    problems = []
    if not settings.credentials_fernet_key:
        problems.append("CREDENTIALS_FERNET_KEY 未设置（重启后已加密凭据将无法解密）")
    if not settings.jwt_secret or settings.jwt_secret == "dev-only-change-me" or len(settings.jwt_secret) < 32:
        problems.append("JWT_SECRET 未设置或长度不足 32 位")
    if problems:
        raise RuntimeError("生产环境配置不完整 → " + "；".join(problems))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _validate_production_config()
    logger.info("lumen api starting (phase 5)")
    yield
    close_queue()
    logger.info("lumen api stopping")


app = FastAPI(title="Lumen API", version="0.5.0", lifespan=lifespan)

# JSON 压缩：只压 application/json，不碰 text/event-stream（见 app/compression.py）
app.add_middleware(JsonGZipMiddleware, minimum_size=1024)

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
app.include_router(goals.router)
app.include_router(ideas.router)
app.include_router(feed.router)


@app.get("/")
def root():
    return {"service": "lumen-api", "version": "0.5.0", "docs": "/docs"}


@app.middleware("http")
async def security_headers(request, call_next):
    """基础安全响应头。

    API 不返回 HTML，所以不需要 CSP；但 nosniff / 禁止被 iframe 嵌入 /
    不泄露 Referer 这几项零成本，能挡掉一类低成本的攻击。
    """
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if _settings.is_production:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response
