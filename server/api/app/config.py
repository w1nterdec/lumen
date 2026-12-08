"""Lumen API — configuration (Phase 0).

All secrets come from the environment. Nothing secret is committed.
See ../.env.example at the repo root.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Lumen API"
    environment: str = "development"  # development | production
    debug: bool = False

    # Postgres — Compose default: postgresql://lumen:lumen@postgres:5432/lumen
    database_url: str = "postgresql+psycopg2://lumen:lumen@localhost:5432/lumen"
    # For local fallback verification only (no Postgres in this sandbox):
    # set DATABASE_URL=sqlite:///./lumen-dev.db
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = "dev-only-change-me"  # REQUIRED to override in production
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 30

    # Fernet key for encrypting connector credentials at rest (credentials table).
    # Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    # Dev-only default is generated at runtime if unset and NEVER used in production.
    credentials_fernet_key: str = ""

    # 允许的浏览器来源（逗号分隔）。Capacitor APK 的 origin 是 https://localhost。
    cors_origins: str = "https://localhost,capacitor://localhost,http://localhost:5173,http://127.0.0.1:5173"

    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # --- Phase 1: OpenRouter (model routing, plan p6) ---
    # No key committed anywhere; without OPENROUTER_API_KEY the chat
    # endpoints answer 503 instead of faking a reply.
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    # Strong model for planning, cheap model for execution/summarisation.
    openrouter_plan_model: str = "anthropic/claude-sonnet-4.5"
    openrouter_exec_model: str = "openai/gpt-4o-mini"
    openrouter_timeout_seconds: float = 120.0

    # --- Phase 1: context budget (plan p6) ---
    # Recent messages kept in the model context; when the stored
    # conversation exceeds this many characters a rolling summary is
    # generated (cheap model) and stored on conversations.summary.
    # Stored messages are NEVER deleted by summarisation.
    chat_context_messages: int = 20
    chat_context_char_threshold: int = 12000
    chat_summary_keep_messages: int = 10

    # --- Phase 1: email-code login (SMTP, optional) ---
    # All empty by default: email-code login is DISABLED and returns 503
    # until a real SMTP provider is configured via these env vars.
    # No provider is invented; password auth keeps working either way.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True
    email_code_ttl_minutes: int = 10
    email_code_length: int = 6

    # --- Phase 2: task engine / connectors / push (plan p6/p8/p9) ---
    # Redis queue name the API enqueues task ids on and the worker pops.
    # If Redis is unreachable the API runs the task synchronously in
    # process instead (documented dev fallback, never silent).
    task_queue_name: str = "lumen:tasks"
    # Local drive root (real files on disk). In Compose this is a volume
    # shared by api + worker. S3-compatible storage is a later provider.
    drive_root: str = "./data/drive"
    # Approval cards expire after this many hours; approving an expired
    # card is rejected and the task is cancelled (plan p6 timeout rule).
    approval_ttl_hours: int = 24
    # Undo window for file writes (recycle bin retention, plan p8).
    recycle_retention_days: int = 30
    # Connector providers. "local" is the real Phase 2 implementation;
    # "caldav"/"s3" are declared interfaces that answer 503 until a real
    # provider is configured + implemented — never fake data.
    calendar_provider: str = "local"
    drive_provider: str = "local"
    caldav_url: str = ""
    caldav_user: str = ""
    caldav_password: str = ""
    s3_endpoint: str = ""
    s3_bucket: str = ""
    # Push: "null" records events to the audit log only. FCM / Jiguang
    # are TODO provider hooks — no account is created in Phase 2.
    push_provider: str = "null"

    # --- Phase 3: browser extraction + scheduler (plan p9/p11) ---
    # Public pages only, no login state. Private/reserved IPs are
    # refused unless browser_allow_private is set (dev/test stub
    # servers run on 127.0.0.1). robots.txt is honoured best-effort:
    # a Disallow for the path refuses the fetch; an unreachable
    # robots.txt does not block it (documented in app/browser.py).
    browser_max_bytes: int = 1_000_000
    browser_timeout_seconds: float = 15.0
    browser_allow_private: bool = False
    browser_user_agent: str = "Lumen/1.0 (+https://lumen.local)"
    # Worker polls due schedules this often (seconds).
    scheduler_poll_seconds: int = 60

    # --- Phase 4: notes, usage cap, backups (plan p9/p10/p11) ---
    # Local markdown notes store (real files on disk, one .md per
    # note, under NOTES_ROOT/<user_id>/). In Compose this is a volume
    # shared by api + worker, like DRIVE_ROOT.
    notes_root: str = "./data/notes"
    # Default authorisation lifetime for the notes connector (days).
    # When it lapses the connector reports "expired" and a reconnect
    # (POST /connectors/notes/connect) renews it — the prototype's
    # "授权已过期" state, made real. A connect with
    # config.expires_in_seconds <= 0 is already expired on arrival
    # (used to demonstrate / test the expired flow).
    notes_default_expiry_days: int = 30
    # Free-tier daily model-token cap (prompt + completion tokens,
    # all models/kinds, per user, UTC day). 0 = unlimited. When the
    # cap is hit, new model calls answer 429 instead of spending more.
    # Free tier is the only plan in Phase 4 — there is NO payment
    # integration; a paid plan would only change these numbers.
    daily_token_cap: int = 100_000
    free_plan_name: str = "free"
    # Backup staging/output directory (host-side scripts, infra/).
    backup_dir: str = "./backups"
    backup_retention_days: int = 7

    # --- Phase 5: 写入配额 ---
    # 本地优先不等于磁盘无限：browser.fetch 早就有 1 MB 上限，但用户上传、
    # agent 写文件、建笔记都没有约束，一个失控的 planner 循环就能把盘写爆。
    max_file_bytes: int = 5_000_000          # 单文件 5 MB
    drive_user_quota_bytes: int = 200_000_000  # 每用户 drive 总量 200 MB

    # --- Phase 5: 反代/身份相关 ---
    # 登录、注册、发验证码的限流（每 IP，窗口内次数）。0 = 关闭。
    login_rate_limit: int = 5      # 每 IP 每 5 分钟
    login_rate_window: int = 300
    code_request_rate_limit: int = 3
    code_request_rate_window: int = 300

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_password and self.smtp_from)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


settings = Settings()
