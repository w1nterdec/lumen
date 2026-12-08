"""按 IP 的轻量限流 —— Redis 计数器，不引新依赖（slowapi 也不需要）。

覆盖点：登录、注册、发验证码。原状态是三者全无限制：
* `/auth/login` 可无限次尝试（bcrypt 只是慢，不是不能试）；
* `/auth/register` 可无限建号；
* `/auth/email-code/request` 可无限调用，把 SMTP 配额刷爆变成邮件轰炸机。

取舍：
* Redis 不可用时**放行**（fail-open）+ warning。限流是加固，不是身份校验。
* key 里带 scope 与窗口长度，改配置不会复用旧计数。
* 记 `X-Forwarded-For` 第一段：部署在 Caddy 后面时 request.client 恒为反代 IP。
"""
import logging

from fastapi import HTTPException, Request, status

from .config import settings
from .queue import _get_client

logger = logging.getLogger(__name__)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def hit(scope: str, identity: str, limit: int, window: int) -> None:
    """窗口内超过 limit 次 → 429。limit<=0 表示关闭。"""
    if limit <= 0:
        return
    try:
        client = _get_client()
    except Exception:
        return
    key = f"lumen:rl:{scope}:{window}:{identity}"
    try:
        n = client.incr(key)
        if n == 1:
            client.expire(key, max(1, window))
        if n > limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"too many requests (limit {limit} per {window}s)",
            )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 — Redis 挂了不该阻断登录
        logger.warning("rate limit 检查跳过: %s", exc)


def guard(request: Request, scope: str, identity: str, limit: int, window: int) -> None:
    """供路由调用的便捷入口：默认把客户端 IP 拼进 identity。"""
    hit(scope, f"{identity}|{client_ip(request)}", limit, window)


def login_guard(request: Request, email: str) -> None:
    guard(request, "login", email.lower(), settings.login_rate_limit, settings.login_rate_window)


def register_guard(request: Request) -> None:
    guard(request, "register", "-", settings.login_rate_limit, settings.login_rate_window)


def code_request_guard(request: Request, email: str) -> None:
    guard(request, "code", email.lower(), settings.code_request_rate_limit,
          settings.code_request_rate_window)