"""Email-code login transport (Phase 1, plan p12 TODO).

Real SMTP only, configured via env (SMTP_HOST/PORT/USER/PASSWORD/FROM).
When nothing is configured, ``send_verification_code`` raises
``EmailNotConfiguredError`` and the endpoints answer 503 — no provider
is invented and no code is ever "sent" into the void.

``_deliver`` is a module-level seam so tests can substitute a fake
transport without touching smtplib.
"""
import smtplib
from email.mime.text import MIMEText

from .config import settings


class EmailNotConfiguredError(Exception):
    """No SMTP provider configured — email-code login is disabled."""


def _deliver(to_email: str, subject: str, body: str) -> None:
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = settings.smtp_from
    msg["To"] = to_email
    if settings.smtp_use_tls:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15)
        server.starttls()
    else:
        server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15)
    try:
        server.login(settings.smtp_user, settings.smtp_password)
        server.sendmail(settings.smtp_from, [to_email], msg.as_string())
    finally:
        server.quit()


def send_verification_code(to_email: str, code: str) -> None:
    if not settings.smtp_configured:
        raise EmailNotConfiguredError(
            "email-code login is not configured: set SMTP_HOST, SMTP_USER, "
            "SMTP_PASSWORD and SMTP_FROM"
        )
    _deliver(
        to_email,
        "Lumen 登录验证码",
        f"你的 Lumen 登录验证码是：{code}\n"
        f"有效期 {settings.email_code_ttl_minutes} 分钟，请勿转发给他人。",
    )
