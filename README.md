<div align="center">

# Lumen

**A local-first personal agent — your data stays on your machine**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white) ![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=white) ![Local-first](https://img.shields.io/badge/Local--first-2E7D32)

本地优先 · Agent · 任务引擎 · 审批闸门 · 无假数据

[快速开始](#run-locally-docker--the-supported-path) · [架构](#layout) · [Web 前端](#web-frontend-appsweb-v20) · [API](#api) · [验证](#verification) · [上线清单](#launch-readiness)

</div>

---

Monorepo for the Lumen personal agent, built from the approved plan
(`../your_files/lumen-deep-dev-plan/lumen-deep-dev-plan.pdf`).

**Current state:** Backend **Phase 4 (launch readiness)** is done — notes connector
(local markdown store with real authorisation expiry + reconnect), free-tier usage
cap with a 429 circuit-breaker, data export + account deletion, backup/restore
scripts + drill, structured JSON logging, and an extended `/health`.
**Web is v2.0**, a real React 18 + Vite + TypeScript app wrapped by Capacitor 9 for
Android — the old static 4-page prototype is gone. Design direction is Editorial
Dark / Brass: cold neutral charcoal `#08090b` with a single brass accent `#c9a063`.
Navigation follows the muse pattern — five icons plus a left drawer; tasks and
approvals are reachable from inside the chat.

## Layout

```
apps/web/         React 18 + Vite + TS frontend (9 pages), Capacitor 9 shell
                  └── android/   real Gradle project, signed release APK
apps/android/     legacy placeholder — config + package.json only (superseded
                  by apps/web/android; kept for reference)
server/api/       FastAPI + SQLAlchemy + Alembic
server/agent/     placeholder — planner/tool loop lands in Phase 1
server/connectors/ interface reference — the live implementation is
                  server/api/app/connectors.py (the API image only
                  ships server/api, so connectors live with the API)
server/worker/    Redis queue consumer — runs the same engine as the
                  API (Dockerfile builds from server/api + worker/main.py)
infra/            docker-compose.yml, Caddyfile, deploy/local-up.sh, backup/restore
docs/muse-ref/    design reference the web navigation was aligned to
prototype/        archived static prototype (superseded by apps/web)
```

## Stack

- **Backend:** FastAPI + PostgreSQL 16 + Redis 7 + Caddy, all in Docker Compose. Models via OpenRouter. Single-machine start; no cloud.
- **Frontend:** React 18 + React Router 6 + Vite 5 + TypeScript 5, no UI library. Capacitor 9 wraps the same build into the Android APK. Styling is plain CSS in four layers (`tokens` / `base` / `components` / `pages`) — every colour, type step and spacing value comes from `tokens.css`; components hard-code nothing. No webfonts: the serif title stack falls back through Iowan / Palatino / Songti SC / SimSun.

## Run locally (Docker — the supported path)

```bash
cp .env.example .env        # set JWT_SECRET + CREDENTIALS_FERNET_KEY
./infra/deploy/local-up.sh  # docker compose up --build -d (migrates, then serves)
curl http://127.0.0.1:8080/health
```

Seed a dev account (dev only, never production):

```bash
docker compose exec api python scripts/seed_dev.py
# dev@example.com / dev-password-123
```

Curl examples:

```bash
# register
curl -s -X POST http://127.0.0.1:8080/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"a-strong-password-123"}'
# login -> copy access_token
curl -s -X POST http://127.0.0.1:8080/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"a-strong-password-123"}'
# me
curl -s http://127.0.0.1:8080/auth/me -H "Authorization: Bearer <access_token>"
# refresh
curl -s -X POST http://127.0.0.1:8080/auth/refresh \
  -H 'Content-Type: application/json' -d '{"refresh_token":"<refresh_token>"}'
```

Persistence check: `docker compose restart api` (or `down` + `up`) and re-run
`/auth/login` + `/auth/me` — the user is still there (Postgres volume `pgdata`).

## Web frontend (apps/web, v2.0)

```bash
cd apps/web
npm install
npm run dev                              # http://127.0.0.1:5173
LUMEN_API=http://<backend> npm run dev    # point at another backend
npm run build                            # tsc -b && vite build
npm run typecheck                        # tsc -b
```

Deploying behind Caddy on the same origin: `npm run build` and hand `dist/` to
Caddy. In the APK, the backend address is typed on the login screen.

### Routes

| Route | Page | Content |
|---|---|---|
| `/` | Chat | conversation list, SSE streaming, stop generation, resend on failure, history re-read after disconnect; tasks and approvals surface inline |
| `/feed` | Feed | 动态 — activity stream |
| `/ideas` | Ideas | 点子 |
| `/goals` | Goals | 目标 |
| `/tasks` | Tasks | state-machine buttons (pause/resume/cancel/retry), step timeline, single-step undo, polling while running |
| `/approvals` | Approvals | pending / history, L3 second confirm (auto-voids after 6s), "always allow" + revoke |
| `/library` | Data | todos / calendar / notes / mail drafts / drive / memories |
| `/settings` | Me | connectors, usage, export, delete account, server address |

`/data` → `/library`, `/me` → `/settings`, `/login` → `/` are redirects kept for old links.

### Design

Direction: **cold neutral charcoal + a single brass accent** (Editorial Dark / Brass).

- Base is `#08090b` with no brown cast — a yellowed base turns the brass muddy. That was the previous version's biggest problem.
- Atmosphere is three layers only: cold ambient light from the top, one warm brass glow bottom-left, corner vignettes, plus 2.5% grain.
- Brass `#c9a063` is the only accent, used 60/30/10: primary buttons, current nav item, user messages, status dots — at most three per screen.
- `backdrop-filter` glass is reserved for layers that genuinely float (nav, input bar, drawer). Ordinary cards use a 1px border + inner highlight + subtle gradient.
- Titles use a light-weight serif (Iowan / Palatino / Songti SC / SimSun), body uses PingFang / HarmonyOS Sans / YaHei; numbers and code are monospace with `tabular-nums`. No webfonts.
- Chat is editorial: AI messages have no bubble, carried by avatar, byline and whitespace; user messages collapse into a solid brass block. Consecutive AI messages show the byline once.
- Motion is 120–480ms, `cubic-bezier(.16,1,.3,1)`, animating only `transform` / `opacity`, honouring `prefers-reduced-motion`.
- Narrow screens get a bottom icon+label nav; ≥1024px switches to a left sidebar; ≥1180px the chat page gains a persistent conversation column.

### Accessibility

- Body contrast ≥ 4.5:1 (`--ink-faint` 5.1:1); UI controls ≥ 3:1.
- Site-wide `:focus-visible` brass outline; every flow completable without a mouse.
- All tappable targets ≥ 44×44 on touch; segmented controls support left/right arrow keys.
- Drawers have `role="dialog"` + focus trap + Esc to close + focus restored on close.
- State is never colour-only: badge indicators differ by circle / square / diamond shape.
- Empty and error states are distinct — a failing API shows the reason plus a retry.
- Page zoom is not disabled; `prefers-reduced-motion` turns off all motion.

The frontend deliberately has **no fake data** (every list comes from the backend; a 503 is shown as a 503), **no permission logic** (approval level and revocability are decided by the backend), and **no UI libraries**.

## API

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/health` | – | liveness; DB + Redis checks (ok / degraded / error) |
| POST | `/auth/register` | – | email + password (≥8 chars) → tokens, 409 on duplicate |
| POST | `/auth/login` | – | → access (30 min) + refresh (30 d) JWTs |
| POST | `/auth/refresh` | refresh JWT | rotates both tokens; access tokens rejected here |
| GET | `/auth/me` | access JWT | current user; 401 without/invalid token |
| POST | `/auth/email-code/request` | – | 6-digit login code by email; 503 if SMTP not configured |
| POST | `/auth/email-code/verify` | – | code → tokens; single-use, 10 min, max 5 attempts |
| POST | `/conversations` | access JWT | create a conversation → 201 |
| GET | `/conversations` | access JWT | list mine, newest first (counts batched) |
| GET | `/conversations/{id}` | access JWT | detail + full message history (resume after disconnect) |
| POST | `/conversations/{id}/messages` | access JWT | SSE stream: `delta` / `done` / `error`; 503 if no model key |
| GET | `/usage` | access JWT | real recorded totals by model + kind |
| POST | `/tasks` | access JWT | plan a prompt into a task → 201; 503 if no model key and no rule-based plan |
| GET | `/tasks` | access JWT | list mine, newest first (counts batched) |
| GET | `/tasks/{id}` | access JWT | detail + step timeline (checkpoints, outputs, errors, undo state) |
| POST | `/tasks/{id}/pause` · `/resume` · `/cancel` · `/retry` | access JWT | state-machine transitions (illegal → 409) |
| POST | `/tasks/{id}/steps/{step_id}/undo` | access JWT | real undo: trash file / delete event / restore event |
| GET | `/approvals` | access JWT | pending cards (action, target, params, diff, revocability + window, rejection effect) |
| GET | `/approvals/history` | access JWT | decided cards incl. "always allow" grants |
| POST | `/approvals/{id}/approve` | access JWT | `{"scope": "once"|"always", "second_confirm": bool}`; L3 needs second_confirm, never "always" |
| POST | `/approvals/{id}/reject` | access JWT | `{"remember_reject": bool}` — remembered rejections auto-suspend next time |
| POST | `/approvals/{id}/revoke-grant` | access JWT | revoke an "always allow" grant |
| GET/POST | `/connectors` · `/connectors/{type}/connect` · `/revoke` | access JWT | statuses / connect (calendar/drive/todo only) / revoke |
| GET/POST | `/drive/files` · `/drive/files/{id}` + `/content` | access JWT | list / upload / metadata / content |
| POST/DELETE | `/drive/files/{id}/restore` · `/drive/files/{id}` | access JWT | restore from / move to recycle bin (30 days) |
| GET/POST | `/todos` · `/todos/{id}/complete` · `/todos/{id}` | access JWT | Lumen-owned todos |
| GET/POST/PATCH/DELETE | `/calendar/events[/{id}]` | access JWT | list (freebusy) / create / update (snapshots) / delete |
| GET | `/mail/messages[/{uid}]` | access JWT | list inbox / read body (real IMAP); 503 if not connected |
| GET/POST | `/mail/drafts[/{id}]` | access JWT | draft-only (never sends) / list / read / delete |
| POST | `/browser/fetch` | access JWT | fetch a public page → title + text; 400 refusal / 502 upstream failure |
| GET/POST/PATCH/DELETE | `/memories[/{id}]` | access JWT | list (incl. approval_deny) / create / edit / delete |
| POST/GET/DELETE | `/schedules[/{id}]` | access JWT | create (once/daily/interval) / list / read / delete |
| POST | `/schedules/{id}/run-now` | access JWT | fire now (creates a real task); 503 if unplannable |
| GET/POST/PATCH/DELETE | `/notes[/{id}]` | access JWT | real markdown files; 503 if disconnected or authorisation expired |
| GET | `/me/usage` | access JWT | plan + daily cap + real recorded usage |
| GET | `/me/export` | access JWT | JSON export of all my data (never credentials) |
| DELETE | `/me` | access JWT | delete account + all data; body `{"confirm": "<my email>"}` required |

There is deliberately **no** `POST /mail/send` and no `mail.send` tool anywhere — mail is draft-only. All business queries filter by `user_id` (`app/deps.py:scoped_query`). Credentials are Fernet-encrypted at rest; the key comes from env, never from the repo.

## How it works (Phases 1–4)

- **Chat (Phase 1).** OpenRouter via `app/openrouter.py` (`trust_env=False`, so host proxy env vars cannot intercept requests). Plan model defaults to `anthropic/claude-sonnet-4.5`, execution model to `openai/gpt-4o-mini`, both overridable in `.env`. Without a key the chat endpoints answer `503 model service not configured` — the API never invents a reply. SSE streams `delta` → `done` (`message_id`, `model`, `usage`), or `error` on failure with no assistant message persisted. A rolling summary condenses messages past `CHAT_CONTEXT_CHAR_THRESHOLD` (12,000) keeping the newest 10; stored messages are never deleted.
- **Task engine (Phase 2).** Seven states (queued → running → awaiting_approval / suspended / done / failed / cancelled) with a checked transition table; illegal moves are 409. The planner (metered strong model) turns a prompt into validated steps — unknown or forbidden actions (mail.send etc.) are rejected. Without a model key, a rule-based planner handles notes → weekly report, todo summary, calendar freebusy by reading real data; anything else 503. API `RPUSH`es task ids to `lumen:tasks`; the worker `BLPOP`s and runs the same engine — if Redis is down the API runs in-process (logged fallback), work is never silently dropped.
- **Approvals (L0–L3).** L0 reads run directly; L1 asks first (an exact triple "always allow" grant skips asking, revocable); L2 asks every time with a before/after diff; L3 asks every time + second confirmation, never "always allow". Cards expire after `APPROVAL_TTL_HOURS` (24); approving an expired card is 410 and cancels the task. "Remember rejection" stores a visible `approval_deny` memory so the same action auto-suspends. Undo is real: file writes → recycle bin, calendar creates → delete, updates → snapshot restore.
- **Connectors (Phase 2–4).** Unified interface (`app/connectors.py`): local calendar, local drive (`DRIVE_ROOT`, 30-day recycle bin), Lumen todos, local markdown notes (`NOTES_ROOT/<user_id>/<id>.md`). Every write step carries an idempotency key (re-running dedupes instead of duplicating). Mail/browser came in Phase 3, notes in Phase 4. Notes authorisation lapses after 30 days (or immediately if `expires_in_seconds <= 0`); an expired connector reports `"expired"` in `GET /connectors` (red in UI) and its calls answer 503 until one-click reconnect.
- **Mail + browser + memory + schedules (Phase 3).** Mail is IMAP with an app password (Fernet-encrypted; Gmail works), draft-only. `POST /browser/fetch` fetches a public page server-side (httpx, no cookies/JS): http/https only, private/reserved IPs refused unless `BROWSER_ALLOW_PRIVATE=true`, robots.txt best-effort, 1 MB cap, 15 s timeout. Long-term memory is keyword-overlap retrieval (CJK bigrams + latin words) + recency, max 5, wired into chat context; the agent does not silently write memories from chat. Schedules are once/daily/interval in UTC; the worker polls every 60 s and fires due schedules through the same planner + engine, so approvals still apply.
- **Usage cap + export + deletion (Phase 4).** `GET /me/usage` returns plan (`free`), `daily_token_cap` (100,000/day, 0 = unlimited), used/remaining/blocked. The cap is a circuit-breaker: chat, planner and report generation all call `check_daily_cap()` before model spend; over the cap the endpoints answer **429** (a fired schedule defers one hour). No payment integration exists. `GET /me/export` downloads all user data as JSON (never credentials). `DELETE /me` requires confirming your own email, then deletes every row plus the whole drive and notes trees; one audit row survives with only the email's SHA-256.
- **Push.** `app/push.py` emits approval-pending / task-done / task-failed events and records them in the audit log. Provider is `null` (records only) — no FCM/Jiguang account exists.
- **Performance (Phase 5).** List endpoints batch-load counts instead of one query per row; `0006_perf_indexes.py` adds composite indexes (run `alembic upgrade head` before deploying). SQLite uses a real pool + WAL / NORMAL / busy timeout; PostgreSQL uses `pool_pre_ping` + 30-min recycle. Response compression is JSON-only (Starlette's default `GZipMiddleware` buffers `text/event-stream` and breaks live streaming). `/health` reuses the app's Redis client. Measure with `python scripts/bench_queries.py --conversations 60 --messages 40 --repeat 5`.

## Tests

```bash
cd server/api
pip install -r requirements.txt
pytest -q        # auth smoke tests + Alembic up/down (SQLite scratch DB)
```

## Verification

Docker is **not available** in the sandbox used for verification, so `docker compose up` was not run there; the Compose file parses as valid YAML (5 services, worker builds from repo root) and is the supported path on a real machine. The same checks were run against SQLite instead — the code is unchanged, only `DATABASE_URL` differs. **Do not use SQLite in production.**

- **pytest:** 31 passed after Phase 2 → 47 after Phase 3 → **58 after Phase 4** (auth, chat SSE, email-code, task engine transitions, approvals, connectors + revoke, real undo, browser extraction, memory CRUD, schedules, notes CRUD + expiry/reconnect, cap 429, export completeness, account deletion, backup restore, extended health, JSON logging). Alembic `upgrade head` / `downgrade` / `upgrade head` creates all 18 tables on scratch SQLite.
- **Live end-to-end (each phase):** register → connect connectors → upload notes → task pauses at approval → approve → done → undo trashes it → server restart, state still there. Phase 4 added: notes expiry → 503 → reconnect → usage cap 429 → export → delete with wrong confirm 400 → delete → re-register. **All checks pass**; test servers were stopped and scratch files removed.
- **Web frontend:** `tsc -b` passes; production build 53 modules, gzip JS ~68.8KB + CSS ~7.0KB. Three viewport widths (375 / 768 / 1440) checked with no horizontal overflow or console errors. Toast, focus rings, error states, drawer, stop-generation and resend exercised for real. A signed release APK was produced and verified.
- **Bugs found by testing and fixed:** decided approval not recognised (re-paused); rule-based planner listed note filenames instead of reading them; planner crashed on non-object model reply; browser extractor dropped `<title>`; `asyncio.run()` inside an event loop; JSON log used `record.createdAt` (nonexistent) instead of `record.created`; backup scripts mishandled absolute SQLite paths; notes regex did not span newlines; cap hit mapped to generic 503 instead of 429.
- **NOT verified:** real OpenRouter calls (no API key in the environment — stub only); real Gmail/IMAP, CalDAV/S3, or push delivery (interfaces only); the Postgres backup/restore path; Docker Compose stack; the APK on a physical device; the muse-aligned nav/feed/ideas/goals pages under a real backend.

## Backup & restore drill

```bash
# 1. Back up (host-side; uses the same env as the api).
BACKUP_DIR=./backups DATABASE_URL=... DRIVE_ROOT=./data/drive NOTES_ROOT=./data/notes \
  ./infra/backup.sh
#    -> ./backups/lumen-backup-<UTC-timestamp>.tar.gz
#       (database dump + drive/ + notes/ + manifest.json).
#       Archives older than BACKUP_RETENTION_DAYS (default 7) are pruned.

# 2. Drill: stop api + worker, restore OVERWRITES live data.
docker compose stop api worker
BACKUP_DIR=./backups DATABASE_URL=... DRIVE_ROOT=./data/drive NOTES_ROOT=./data/notes \
  ./infra/restore.sh ./backups/lumen-backup-<timestamp>.tar.gz
docker compose start api worker
#    Then log in and confirm a pre-backup conversation/task/note still matches.
#    Postgres restore needs an EMPTY database; SQLite restore replaces the db file.
```

A backup that has never been restored is not a backup. Run this before the first
public test and after any storage change. Verified in-repo by
`tests/test_phase4.py::test_backup_restore_round_trip_sqlite` (SQLite path only).

## Monitoring

- **Logs:** `docker compose logs -f api worker` — JSON lines; filter with `jq`, e.g. `jq 'select(.level=="ERROR")'`. Watch for `ERROR` lines, repeating `redis not reachable` (Redis down — tasks still run in-process), `schedule check failed` (DB down), `daily model-token cap reached` (normal).
- **Health:** poll `GET /health`; alert when `status != "ok"` for more than a fe