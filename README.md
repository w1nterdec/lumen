# Lumen

Monorepo for the Lumen personal agent, built from the approved plan
(`../your_files/lumen-deep-dev-plan/lumen-deep-dev-plan.pdf`).

**Backend: Phase 4 (launch readiness) is done** — notes connector (the last
one — local markdown store with real authorisation expiry + reconnect),
free-tier usage cap with a 429 circuit-breaker, data export + account
deletion, backup/restore scripts + drill, structured JSON logging, and an
extended /health. Phases 0–3 are unchanged apart from migration 0005 (notes
table).

**Web: v2.0, a real React app** — the old static 4-page prototype is gone.
`apps/web` is now React 18 + Vite + TypeScript, wrapped by Capacitor 9 for the
Android APK. Design direction is Editorial Dark / Brass: cold neutral
charcoal `#08090b` with a single brass accent `#c9a063`. Navigation follows
the muse pattern — five icons plus a left drawer; tasks and approvals are
reachable from inside the chat.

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
infra/            docker-compose.yml, Caddyfile, deploy/local-up.sh
docs/muse-ref/    design reference the web navigation was aligned to
```

## Stack

Backend: FastAPI + PostgreSQL 16 + Redis 7 + Caddy, all in Docker Compose.
Models via OpenRouter (Phase 1). Single-machine start; no cloud.

Frontend: React 18 + React Router 6 + Vite 5 + TypeScript 5, no UI library.
Capacitor 9 wraps the same build into the Android APK. Styling is plain CSS
in four layers (`tokens` / `base` / `components` / `pages`) — every colour,
type step and spacing value comes from `tokens.css` variables; components
hard-code nothing. No webfonts: the serif title stack falls back through
Iowan / Palatino / Songti SC / SimSun.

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

Persistence check: `docker compose restart api` (or `down` + `up`) and
re-run `/auth/login` + `/auth/me` — the user is still there (Postgres
volume `pgdata`).

## Web frontend (apps/web, v2.0)

Run it against a local or remote backend:

```bash
cd apps/web
npm install
npm run dev                              # http://127.0.0.1:5173
LUMEN_API=http://<后端> npm run dev       # point at another backend
npm run build                            # tsc -b && vite build
npm run typecheck                        # tsc -b
```

Deploying behind Caddy on the same origin: `npm run build` and hand `dist/`
to Caddy. In the APK, the backend address is typed on the login screen.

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

`/data` → `/library`, `/me` → `/settings`, `/login` → `/` are redirects kept
for old links.

### Design

Direction: **cold neutral charcoal + a single brass accent** (Editorial
Dark / Brass).

- Base is cold neutral charcoal `#08090b` with no brown cast — a yellowed
  base turns the brass muddy and makes the whole screen look dirty. That was
  the previous version's biggest problem.
- Atmosphere is three layers only: a cold ambient light from the top, one
  warm brass glow bottom-left, corner vignettes, plus 2.5% grain.
- Brass `#c9a063` is the only accent, used 60/30/10: primary buttons, the
  current nav item, user messages, status dots — at most three per screen.
- `backdrop-filter` glass is reserved for layers that genuinely float
  (nav, input bar, drawer). Ordinary cards use a 1px border + inner
  highlight + subtle gradient; no more whole-page glass.
- Titles use a **light-weight serif** (Iowan / Palatino / Songti SC / SimSun),
  body uses PingFang / HarmonyOS Sans / YaHei; numbers and code are
  monospace with `tabular-nums`. No webfonts — domestic networks, APK size
  and first-paint budget all argue against them.
- Chat is editorial: AI messages have no bubble, carried by avatar, byline
  and whitespace; user messages collapse into a solid brass block.
  Consecutive AI messages show the byline once.
- Motion is 120–480ms, `cubic-bezier(.16,1,.3,1)`, animating only
  `transform` / `opacity`, and honours `prefers-reduced-motion`.
- Narrow screens get a bottom icon+label nav; ≥1024px switches to a left
  vertical sidebar; ≥1180px the chat page gains a persistent conversation
  column.

### Accessibility

- Body contrast ≥ 4.5:1 (`--ink-faint` 5.1:1, so faint explanatory text
  passes too); UI controls ≥ 3:1.
- Site-wide `:focus-visible` brass outline; every flow is completable
  without a mouse.
- All tappable targets ≥ 44×44 on touch; segmented controls support
  left/right arrow keys.
- Drawers have `role="dialog"` + focus trap + Esc to close + focus restored
  on close.
- State is never colour-only: badge indicators differ by circle / square /
  diamond shape.
- Empty and error states are distinct — a failing API shows the reason plus
  a retry, instead of pretending the list is empty.
- Page zoom is not disabled; `prefers-reduced-motion` turns off all motion.

### What the frontend deliberately does not do

- No fake data: every list comes from the backend; a 503 is shown as a 503.
- No permission logic in the client: approval level and revocability are
  decided by the backend.
- No unnecessary UI libraries.

## Tests

```bash
cd server/api
pip install -r requirements.txt
pytest -q        # auth smoke tests + Alembic up/down (SQLite scratch DB)
```

## Phase 5 performance notes

- List endpoints no longer issue one SQL query per row. `GET /conversations`,
  `GET /tasks` and `GET /me/export` batch-load counts and children.
- `alembic/versions/0006_perf_indexes.py` adds the composite indexes those
  queries need (`user_id + updated_at`, `conversation_id + created_at`, …).
  Run `alembic upgrade head` before deploying.
- SQLite now uses a real connection pool plus WAL / NORMAL sync / busy timeout;
  PostgreSQL uses `pool_pre_ping` + 30-minute recycle.
- Response compression is JSON-only (`app/compression.py`). Starlette's
  default `GZipMiddleware` also buffers `text/event-stream`, which breaks
  live token streaming on mobile clients.
- `/health` reuses the application's Redis client instead of creating a new
  connection on every probe, with a hard socket timeout.
- Measure locally with:
  `python scripts/bench_queries.py --conversations 60 --messages 40 --repeat 5`

## Local verification without Docker

This sandbox has no Docker/Postgres/Redis, so the same checks were run
against SQLite instead — see "Verification" below. The code is
unchanged; only `DATABASE_URL` differs. Do not use SQLite in production.

## API (Phase 0 + Phase 1)

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/health` | – | liveness |
| POST | `/auth/register` | – | email + password (≥8 chars) → tokens, 409 on duplicate |
| POST | `/auth/login` | – | → access (30 min) + refresh (30 d) JWTs |
| POST | `/auth/refresh` | refresh JWT | rotates both tokens; access tokens rejected here |
| GET | `/auth/me` | access JWT | current user; 401 without/invalid token |
| POST | `/auth/email-code/request` | – | sends a 6-digit login code by email; 503 if SMTP not configured |
| POST | `/auth/email-code/verify` | – | verifies the code → tokens; single-use, 10 min, max 5 attempts |
| POST | `/conversations` | access JWT | create a conversation → 201 |
| GET | `/conversations` | access JWT | list mine, newest first |
| GET | `/conversations/{id}` | access JWT | detail + full message history (resume after disconnect) |
| POST | `/conversations/{id}/messages` | access JWT | SSE stream: `delta` / `done` / `error` events; 503 if no model key |
| GET | `/usage` | access JWT | real recorded totals (calls, tokens in/out) by model + kind |
| POST | `/tasks` | access JWT | plan a prompt into a task (planner) and start it → 201; 503 if no model key and no rule-based plan matches |
| GET | `/tasks` | access JWT | list mine, newest first |
| GET | `/tasks/{id}` | access JWT | detail + step timeline (checkpoints, outputs, errors, undo state) |
| POST | `/tasks/{id}/pause` | access JWT | running/queued → suspended |
| POST | `/tasks/{id}/resume` | access JWT | suspended/failed → re-run from the failed step (done steps kept) |
| POST | `/tasks/{id}/cancel` | access JWT | → cancelled (terminal; done/cancelled cannot move) |
| POST | `/tasks/{id}/retry` | access JWT | same as resume (failed → queued → run) |
| POST | `/tasks/{id}/steps/{step_id}/undo` | access JWT | real undo: trash written file / delete created event / restore updated event |
| GET | `/approvals` | access JWT | pending cards (complete: action, target, params, diff, revocability + window, rejection effect) |
| GET | `/approvals/history` | access JWT | decided cards incl. "always allow" grants |
| POST | `/approvals/{id}/approve` | access JWT | `{"scope": "once"|"always", "second_confirm": bool}`; L3 needs second_confirm; L3 never "always" |
| POST | `/approvals/{id}/reject` | access JWT | `{"remember_reject": bool}` — remembered rejections auto-suspend next time |
| POST | `/approvals/{id}/revoke-grant` | access JWT | revoke an "always allow" grant |
| GET | `/connectors` | access JWT | all six types with real status (no row = disconnected) |
| POST | `/connectors/{type}/connect` | access JWT | calendar/drive/todo only; mail/browser/notes → 503 until Phase 3/4 |
| POST | `/connectors/{type}/revoke` | access JWT | deletes stored tokens + audit log |
| GET/POST | `/drive/files` | access JWT | list / upload a file (direct user action) |
| GET | `/drive/files/{id}` + `/content` | access JWT | metadata / file content |
| POST/DELETE | `/drive/files/{id}/restore` · `/drive/files/{id}` | access JWT | restore from / move to recycle bin (30 days) |
| GET/POST | `/todos` | access JWT | Lumen-owned todos |
| POST/DELETE | `/todos/{id}/complete` · `/todos/{id}` | access JWT | complete / delete |
| GET/POST | `/calendar/events` | access JWT | list (freebusy window) / create event |
| PATCH/DELETE | `/calendar/events/{id}` | access JWT | update (snapshots old values) / delete |
| GET | `/mail/messages` | access JWT | list inbox subjects (real IMAP); 503 if mail not connected |
| GET | `/mail/messages/{uid}` | access JWT | read one message body (real IMAP) |
| POST/GET | `/mail/drafts` | access JWT | create a draft (never sends) / list drafts |
| GET/DELETE | `/mail/drafts/{id}` | access JWT | read / delete a draft |
| POST | `/browser/fetch` | access JWT | fetch a public page → title + extracted text; 400 on refusal, 502 on upstream failure |
| GET/POST | `/memories` | access JWT | list (all kinds, incl. approval_deny) / create preference|fact |
| PATCH/DELETE | `/memories/{id}` | access JWT | edit (not approval_deny) / delete |
| POST/GET | `/schedules` | access JWT | create a schedule (once/daily/interval) / list |
| GET/DELETE | `/schedules/{id}` | access JWT | read / delete a schedule |
| POST | `/schedules/{id}/run-now` | access JWT | fire now (creates a real task); 503 if the prompt cannot be planned |
| GET/POST | `/notes` | access JWT | list / create a note (real markdown file); 503 if notes not connected or authorisation expired |
| GET/PATCH/DELETE | `/notes/{id}` | access JWT | read / edit / delete a note (file deleted with the row) |
| GET | `/me/usage` | access JWT | plan + daily cap + real recorded usage (per-model totals) |
| GET | `/me/export` | access JWT | download a JSON export of all my data (no credentials, ever) |
| DELETE | `/me` | access JWT | delete the account + all data; body `{"confirm": "<my email>"}` required |

There is deliberately **no** `POST /mail/send` and no `mail.send`
tool anywhere (planner, engine, connectors): mail is draft-only.
Asking the agent to send mail plans a draft instead.

All business queries filter by `user_id` (`app/deps.py:scoped_query`).
Credentials (connector tokens, Phase 2+) are Fernet-encrypted at rest;
the key comes from env, never from the repo.

## Phase 1 notes

- **OpenRouter (chat).** Set the model key in `.env` (see `.env.example`):
  plan model defaults to `anthropic/claude-sonnet-4.5`, execution model to
  `openai/gpt-4o-mini`; both are overridable via env. Without a key the
  chat endpoints answer `503 model service not configured` — the API never
  invents a reply. Model calls go through `app/openrouter.py`
  (`trust_env=False`, so host proxy env vars can never break or intercept
  the request).
- **SSE contract.** `POST /conversations/{id}/messages` streams
  `data: {"type": "delta", ...}` chunks, then
  `{"type": "done", "message_id": ..., "model": ..., "usage": {...}}`.
  On a model/network failure it streams `{"type": "error", ...}` and
  persists no assistant message. The user message is persisted before
  streaming starts; disconnecting mid-stream loses only the in-flight
  reply, which can be re-requested — history is re-read via
  `GET /conversations/{id}`.
- **Rolling summary.** When a conversation exceeds
  `CHAT_CONTEXT_CHAR_THRESHOLD` characters (default 12000), the cheap
  model condenses all but the newest `CHAT_SUMMARY_KEEP_MESSAGES`
  (default 10) messages into `conversations.summary`. Stored messages are
  never deleted. The summary call is metered as `kind="summary"`.
- **Usage.** Every model call upserts a `usage_records` row
  (user, date, model, kind). `GET /usage` reports only recorded rows —
  there are no fake numbers anywhere. If a provider returns no usage
  object, tokens are estimated at ~4 chars/token and the code says so.
- **Email-code login.** Disabled unless SMTP is configured in `.env`
  (`SMTP_HOST/PORT/USER/PASSWORD/FROM`). Without it the endpoints answer
  503 and password auth is untouched. Codes are 6 digits, 10-minute
  expiry, single-use, max 5 attempts; only the SHA-256 hash is stored.
- **Web.** The static prototype this note described has been replaced by the
  React app in `apps/web` — see "Web frontend" above. The chat page calls the
  real SSE endpoint (conversation id in `localStorage`, history re-loaded on
  open, stop generation, resend on failure). If the API is unreachable it
  shows an error state, never a fake reply.
- **No fake data.** No demo user, no seeded usage, no canned replies in
  the app. `server/api/scripts/fake_openrouter.py` is a dev-only stub
  for local end-to-end checks (labelled as such in every reply).

## Phase 2 notes

- **Task engine.** Seven states (queued → running → awaiting_approval /
  suspended / done / failed / cancelled) with a checked transition
  table in `app/engine.py`; illegal moves are 409. The planner
  (strong model via `chat_complete`, metered kind="plan") turns a
  prompt into validated steps — unknown or forbidden actions
  (mail.send etc.) are rejected, never executed. Without a model key
  the rule-based planner handles three known scenarios (notes →
  weekly report, todo summary, calendar freebusy) by reading the
  user's real drive/todos/calendar; anything else answers 503.
- **Approvals (L0–L3).** L0 reads run directly; L1 asks first (an
  "always allow" grant bound to the exact connector+action+target
  triple skips asking, revocable from history); L2 asks every time
  with a before/after diff; L3 asks every time + second
  confirmation, never "always allow". Email sending has no tool at
  all (product-level ban). Cards expire after `APPROVAL_TTL_HOURS`
  (default 24); approving an expired card is 410 and cancels the
  task. Rejection suspends the task; "remember rejection" stores a
  visible `approval_deny` memory so the same action auto-suspends.
- **Connectors.** Unified interface (`app/connectors.py`): local
  calendar (events in `calendar_events`, snapshots for undo), local
  drive (files under `DRIVE_ROOT`, rows in `files`, 30-day recycle
  bin), Lumen todos (`todos` table). CalDAV and S3 are declared
  interfaces that answer 503 until configured + implemented.
  mail/browser/notes stay disconnected until Phase 3/4. Every
  write step carries an idempotency key; re-running a done step is
  impossible (checkpoints) and re-creating the same file/event with
  the same key dedupes instead of duplicating.
- **Queue + worker.** API `RPUSH`es task ids onto Redis list
  `lumen:tasks`; the worker `BLPOP`s and runs the same engine. If
  Redis is down the API runs the task synchronously in-process
  (logged fallback) and the worker retries — work is never silently
  dropped. The worker image builds from the same `server/api` code
  as the API so the two can never drift.
- **Push.** `app/push.py` emits approval-pending / task-done /
  task-failed events and records them in the audit log. Provider is
  `null` (records only) — no FCM/Jiguang account exists; adding one
  only means implementing `PushProvider.send`.
- **Undo is real.** File writes → recycle bin (restorable);
  calendar creates → delete; calendar updates → snapshot restore;
  todo creates → delete. Read-only/internal steps are not undoable
  (409).
- **Web.** The task page renders real tasks / timeline / stats, approval
  buttons call the real approve/reject endpoints, connector toggles call
  real connect/revoke. See "Web frontend" above for the current app.

## Prototype walkthrough (manual)

```bash
# 1. register + login (see curl examples above), then:
curl -s -X POST http://127.0.0.1:8080/connectors/drive/connect -H "Authorization: Bearer $T" -d '{}'
curl -s -X POST http://127.0.0.1:8080/drive/files -H "Authorization: Bearer $T" \
  -d '{"path":"Notes/1.md","content":"# 纪要 1\n- 决议：上线灰度 10%"}'
curl -s -X POST http://127.0.0.1:8080/drive/files -H "Authorization: Bearer $T" \
  -d '{"path":"Notes/2.md","content":"# 纪要 2\n- 决议：周五前完成回归测试"}'
# 2. create the task (rule-based planner works with no model key)
curl -s -X POST http://127.0.0.1:8080/tasks -H "Authorization: Bearer $T" \
  -d '{"prompt":"把会议纪要整理成周报，写到 /Reports/2026-12-01-周报.md"}'
#    -> status awaiting_approval; GET /approvals shows the full card
# 3. approve once with the card id, then GET /tasks/{id} -> done,
#    GET /drive/files shows Reports/2026-12-01-周报.md with real content
# 4. POST /tasks/{id}/steps/{step_id}/undo -> file moves to the recycle bin
```

## Decisions / TODOs

- **Auth is email + password, plus email-code login when SMTP is set.**
  Email-code login was the Phase 0 TODO; it is implemented in Phase 1
  and gated on real SMTP configuration — no provider is invented.
- **No deployment.** Nothing in this repo touches Vultr or any cloud;
  Caddy is bound to `127.0.0.1:8080`, plain HTTP, local only.

## Verification (this environment, 2026-12-01, Phase 2)

- Docker is **not available** in this sandbox, so `docker compose up`
  could **not** be run here. The Compose file parses as valid YAML
  (5 services; worker now builds from the repo root with
  `server/worker/Dockerfile`) and is the supported path on a real machine.
- `pytest -q` — **31 passed** (8 Phase 0 + 6 chat + 4 email-code +
  1 migration + 12 Phase 2): prototype scenario end-to-end, reject →
  suspend, illegal transitions 409, retry from failed step, drive
  idempotency dedup, always-allow grant + revoke, remembered
  rejection, real undo + restore, calendar L2 diff card + undo,
  todos + connector revoke, user isolation, rule-based planner +
  unknown-prompt 503, forbidden mail.send rejected. Alembic
  `upgrade head` / `downgrade base` / `upgrade head` on scratch
  SQLite creates all 15 tables.
- Live end-to-end (`/tmp/lumen_p2_verify.py`, uvicorn + scratch
  SQLite + tmp drive root, no model key): register → connect
  drive/calendar/todo → upload 2 notes → task pauses at approval →
  approve once → done → report file contains the real note content
  → undo trashes it → server restart, login again, task + steps +
  undo state still there. **ALL PASS**.
- Worker smoke: `server/worker/main.py` starts, logs the Redis
  retry loop, stays alive with no Redis (12s timeout run).
- **Two real bugs found by testing and fixed:** (1) approving a
  card created a fresh card and paused again — the engine did not
  recognise a decided approval for the step; (2) the rule-based
  planner listed note filenames instead of reading them, so the
  generated report had no content — it now plans explicit reads of
  the notes that really exist on the drive. Also fixed along the
  way: a `Connector` name collision (ABC vs model), a relative
  import in the connector audit helper, an SQLite-naive-datetime
  comparison on approval expiry, a missing
  `awaiting_approval → queued` transition, and a unique-constraint
  migration that SQLite cannot ALTER.
- **NOT verified:** real OpenRouter planning (no API key exists in
  this environment and none was created or requested — the planner
  was tested with a fake client and the rule-based path live);
  real CalDAV/S3 providers (declared 503 interfaces, not
  implemented); real push delivery (null provider records events
  to the audit log only); Docker Compose stack; the web UI in a
  browser (JS syntax checked with `node --check`, not clicked
  through).

## Next: Phase 5

Phase 4 is complete (see "Phase 4 notes" below). Remaining before a real
public test, in rough order: put a real OpenRouter key in `.env` and run the
chat/planning paths against it; run the Compose stack on a real machine
(Postgres + Redis) and re-run the backup drill against Postgres; connect one
real mail account and one real notes/calendar/drive provider; run the worker
+ API for a week of internal use on a real device and confirm no data loss;
then open registration to the first testers.

## Phase 4 notes

- **Notes connector (the last one).** Real local markdown store:
  one `.md` file per note under `NOTES_ROOT/<user_id>/<id>.md`
  (`# <title>` header + body), indexed by the `notes` table.
  `GET/POST/PATCH/DELETE /notes`; the planner also has a
  rule-based "记笔记：标题 / 内容" scenario and a model path
  (`notes.list/read/create/update/delete` in the allow-list).
  Authorisation lapses after `NOTES_DEFAULT_EXPIRY_DAYS`
  (default 30) — or immediately if connected with
  `config.expires_in_seconds <= 0`. An expired connector reports
  `"expired"` in `GET /connectors` (red in the UI) and every
  notes call answers 503 until it is reconnected; reconnect is
  the same connect endpoint, one click, no new credentials for
  the local provider. That is the prototype's "授权已过期" state,
  made real instead of displayed.
- **Usage cap (free tier).** `GET /me/usage` returns the plan
  (`free`), `daily_token_cap` (default 100_000 tokens/day/user,
  `DAILY_TOKEN_CAP`, 0 = unlimited), tokens used today, remaining,
  and `blocked`. The cap is a circuit-breaker, not a display:
  chat, the planner, and the engine's report-generation helper
  all call `check_daily_cap()` before any model spend; over the
  cap the chat and task endpoints answer **429** (a fired
  schedule defers one hour instead of spending). There is NO
  payment integration and no card is ever collected — the only
  plan is free; a paid plan would only change these numbers.
- **Data export & account deletion.** `GET /me/export` downloads
  a JSON file with conversations + messages, tasks + steps,
  approvals, memories, files (metadata), todos, calendar events,
  email drafts, schedules, notes (with content), usage, and
  connector statuses — never credentials. `DELETE /me` requires
  `{"confirm": "<your own email>"}` (anything else is 400) and
  then deletes every row the user owns, plus their whole drive
  and notes trees on disk; the old tokens stop working because
  the user row is gone. One audit row survives with only the
  email's SHA-256, so the deletion itself stays traceable.
- **Backup & restore drill.** `infra/backup.sh` /
  `infra/restore.sh` (see "Backup & restore drill" below).
- **Logging & health.** API + worker log structured JSON, one
  object per line on stdout (`app/logging_config.py`) — filter
  with `jq`, no third-party service. `GET /health` reports real
  checks: database (`SELECT 1`) and Redis (PING); status is
  `ok` only when both answer, `degraded` when Redis is down
  (the API keeps working via the in-process task fallback),
  `error` when the database is down.
- **Web.** The connectors page refreshes real statuses on load (notes shows
  expired/reconnect for real); settings shows the real quota from
  `/me/usage` instead of the prototype's fake 812/1000, plus a working
  export download and a delete-account flow (email confirmation, then back to
  the login page). See "Web frontend" above.

## Backup & restore drill

```bash
# 1. Take a backup (host-side; uses the same env as the api).
BACKUP_DIR=./backups DATABASE_URL=... DRIVE_ROOT=./data/drive NOTES_ROOT=./data/notes \
  ./infra/backup.sh
#    -> ./backups/lumen-backup-<UTC-timestamp>.tar.gz
#       (database dump + drive/ + notes/ + manifest.json).
#       Archives older than BACKUP_RETENTION_DAYS (default 7) are pruned.

# 2. Drill: restore into a scratch copy and verify.
#    Stop api + worker first; restore OVERWRITES live data.
docker compose stop api worker
BACKUP_DIR=./backups DATABASE_URL=... DRIVE_ROOT=./data/drive NOTES_ROOT=./data/notes \
  ./infra/restore.sh ./backups/lumen-backup-<timestamp>.tar.gz
docker compose start api worker
#    Then check: log in, open a conversation/task/note created
#    before the backup, and confirm the content matches.
#    Postgres restore needs an EMPTY database (the dump has
#    CREATE TABLE); SQLite restore replaces the db file.
```

A backup that has never been restored is not a backup. Run the
drill above before the first public test, and repeat it after any
storage change. The drill is verified in this repo by
`tests/test_phase4.py::test_backup_restore_round_trip_sqlite`
(SQLite path only — see "Verification" below).

## Monitoring (what to watch)

- Logs: `docker compose logs -f api worker` — JSON lines; filter
  with `jq`, e.g. `... | jq 'select(.level=="ERROR")'`.
  Watch for: `ERROR` lines (anything), `redis not reachable`
  repeating (Redis down — tasks still run in-process, but fix it),
  `schedule check failed` (DB down — schedules stop firing),
  `daily model-token cap reached` (a user hit the free cap — normal,
  not an error).
- Health: poll `GET /health`; alert when `status != "ok"` for more
  than a few minutes, and treat a persistent `degraded` as a
  page-worthy warning (Redis down).
- Backups: alert when no archive newer than 25 hours exists in
  `BACKUP_DIR`.

## Launch-readiness checklist (Phase 4 acceptance, plan p11)

| Item | Status |
|---|---|
| Notes connector real, expiry + reconnect demonstrated | ✅ verified (tests + live run) |
| Usage cap enforced (429) + quota view real | ✅ verified (tests + live run) |
| Data export complete, no secrets in it | ✅ verified (tests + live run) |
| Account deletion removes rows + files, tokens die | ✅ verified (tests + live run) |
| Backup/restore drill passed (SQLite) | ✅ verified (test); Postgres path scripted, **not run** |
| Structured JSON logging, /health with DB/Redis checks | ✅ verified (tests + live run) |
| One week of real-device internal testing, no data loss | ❌ **not done** — needs a real device + real usage over time |
| Docker Compose stack actually run (Postgres/Redis) | ❌ **not run** — this sandbox has no Docker; YAML only validated |
| Real OpenRouter model calls (chat/planning) | ❌ **not done** — no API key exists here; stub only |
| Real providers (Gmail/IMAP, CalDAV/S3, push) | ❌ **not done** — interfaces only; local providers used |
| Public test | ❌ not ready until the rows above are done |

What remains before a real public test: put a real OpenRouter key
in `.env` and run the chat/planning paths against it; run the
Compose stack on a real machine (Postgres + Redis) and re-run the
backup drill against Postgres; connect one real mail account and
one real notes/calendar/drive provider; run the worker + API for a
week of internal use on a real device and confirm no data loss;
then open registration to the first testers.

## Phase 3 notes

- **Mail (draft only).** One real path: IMAP with an app password,
  configured per user when they connect the mail connector
  (`POST /connectors/mail/connect` with
  `{imap_host, imap_port, imap_user, imap_password}` — Gmail works
  with an app password; the password is Fernet-encrypted in the
  credentials table). Unconnected mail answers 503, never fake mail.
  Drafts live in the `email_drafts` table and are reviewable at
  `GET /mail/drafts`; nothing is ever sent. The planner's
  `mail.draft` step is L1 (approval-gated); `mail.send` is rejected
  as forbidden.
- **Browser (read-only).** `POST /browser/fetch` fetches a public
  page server-side (httpx, no cookies, no JS) and returns title +
  plain text (stdlib html.parser, scripts/styles stripped). Guards:
  http/https only, private/reserved IPs refused unless
  `BROWSER_ALLOW_PRIVATE=true` (dev/test stub servers), robots.txt
  honoured best-effort (explicit Disallow refuses; unreachable
  robots.txt does not block), 1 MB cap (`BROWSER_MAX_BYTES`),
  15 s timeout. The planner also has a rule-based page-fetch
  scenario, so `抓取这个网页：<url>` works with no model key.
- **Long-term memory.** `GET/POST/PATCH/DELETE /memories` — every
  memory the agent could use is visible here, including Phase 2's
  `approval_deny` records (listed and deletable, not editable).
  Retrieval is v1 keyword-overlap (CJK bigrams + latin words) +
  recency bonus, max 5, wired into chat context
  (`app/context.py`); irrelevant memories are excluded.
  Auto-save policy: the agent does NOT silently write memories
  from chat in Phase 3 — memories come from the user or from an
  explicit visible flow (approval "remember rejection").
- **Scheduled tasks.** `POST /schedules` with `schedule_type`
  once/daily/interval; `next_run_at` / `time_of_day` are UTC (the
  API has no per-user timezone yet — stated here so nobody is
  surprised). The worker polls every `SCHEDULER_POLL_SECONDS`
  (default 60 s) and fires due schedules through the same planner +
  engine as a chat request, so approvals still apply. After firing:
  once disables, daily advances +1 day, interval advances by
  `interval_seconds`. An unplannable prompt defers one hour and is
  audited, never hot-loops. Push is still the null provider: the
  firing is audit-logged, no delivery is invented.
- **Web.** The settings page has a real memory manager (add/delete) and a
  real email-draft form + list (draft only, labelled as such); the mail
  connector toggle prompts for IMAP config; a bare URL or `抓取 <url>` in
  chat calls the real browser-fetch endpoint. See "Web frontend" above.

## Verification (this environment, 2026-12-01, Phase 3)

- Docker is **not available** in this sandbox, so `docker compose up`
  could **not** be run here. The Compose file parses as valid YAML
  and is the supported path on a real machine.
- `pytest -q` — **47 passed** (31 from Phases 0–2 + 16 Phase 3):
  mail list/read through a fake IMAP transport (real IMAP parsing),
  draft-only via API and via the planner (L1 approval, then a real
  draft row), mail.send forbidden, no `/mail/send` route, mail
  isolation + revoke; browser extraction against a local stub HTTP
  server (scripts stripped, robots Disallow refused, private IP
  refused, non-http refused), page-fetch via the rule-based task
  planner; memory CRUD + isolation + retrieval feeding chat context
  (relevant in, irrelevant out) + approval_deny visible but never
  in context; schedules interval/once/daily firing, unplannable
  prompt deferring, run-now, delete, isolation, validation;
  mail/browser connectors now implemented, notes still 503.
  Alembic `upgrade head` / `downgrade 0003` / `upgrade head` on
  scratch SQLite creates all 17 tables.
- Live end-to-end (`/tmp/lumen_p3_verify.py`, uvicorn + scratch
  SQLite + tmp drive + local stub page, no model key): register →
  memory create+list → mail unconnected 503 → draft create+list →
  browser fetch (title + text, scripts stripped) → schedule
  run-now creates a real done task → server restart, login again,
  memory + draft + schedule still there. **ALL PASS**.
- Worker smoke (no Redis, `SCHEDULER_POLL_SECONDS=2`): the worker
  fired a due one-off schedule (fired=True, disabled afterwards,
  task created) even with Redis down; the task itself failed
  correctly because the artificially seeded user had never
  connected the todo connector — the firing path, not the task
  content, was what this smoke test verified (the API run-now path
  with a connected todo connector completes the same task as done).
- **Three real bugs found by testing and fixed:** (1) the planner
  crashed with AttributeError on a non-object model reply instead
  of PlannerError — now a clean 503; (2) the browser extractor
  dropped `<title>` because `<head>` was in the skip list; (3)
  `asyncio.run()` inside the browser connector failed when the
  task endpoint runs inside an event loop — fetching now runs on
  its own thread (`fetch_page_sync`). Also fixed along the way:
  schedule times are now returned as unambiguous UTC ISO strings
  (SQLite stores them naive).
- **NOT verified:** real Gmail/IMAP against a live mailbox (the
  IMAP code path is real and was tested against a fake transport;
  no real account was touched); real external pages (only a local
  stub server); real push delivery (null provider records events
  to the audit log only); Docker Compose stack; the web UI in a
  browser (JS syntax checked with `node --check`, not clicked
  through).

## Verification (this environment, 2026-12-01, Phase 4)

- Docker is **not available** in this sandbox, so `docker compose up`
  could **not** be run here. The Compose file parses as valid YAML
  (5 services; api + worker now share the `notesdata` volume and
  `DAILY_TOKEN_CAP`/`NOTES_ROOT` env) and is the supported path on a
  real machine.
- `pytest -q` — **58 passed** (47 from Phases 0–3 + 11 Phase 4):
  notes CRUD against real markdown files, expiry + one-click
  reconnect, notes isolation, notes via task + L1 approval, usage
  cap blocking chat (429) and the planner (429) with real quota
  reporting, export completeness + no secrets, account deletion
  (wrong confirm 400, rows + drive/notes files gone, tokens dead,
  re-register works), backup/restore round-trip with the real
  scripts, extended health, JSON logging. Alembic
  `upgrade head` / `downgrade 0004` / `upgrade head` on scratch
  SQLite creates all 18 tables (17 + notes).
- Live end-to-end (`/tmp/lumen_p4_verify.py`, uvicorn + scratch
  SQLite + tmp drive/notes + local fake OpenRouter, cap 30):
  register → notes connect → create/read/update/delete a real .md
  file → connect already-expired → status "expired", calls 503 →
  reconnect → chat call 1 (19 tokens used, 11 left) → call 2
  (38 used, blocked) → call 3 refused 429 → export (no secrets)
  → delete with wrong confirm 400 → delete → login fails →
  server restart → re-register, fresh account, zero usage.
  **23 checks, ALL PASS.** All test servers stopped, scratch
  files removed.
- Worker smoke (no Redis, no Postgres): worker starts, logs
  structured JSON, schedule check fails gracefully, Redis retry
  loop stays alive.
- **Three real bugs found by testing and fixed:** (1) the JSON
  log formatter used `record.createdAt` (does not exist) instead
  of `record.created` — every log line failed to format; (2) the
  Phase 4 tests hit "no such table" in the chat SSE path because
  the session factory was not pointed at the test engine (same
  pattern as Phase 1's chat tests); (3) the backup scripts'
  SQLite URL parsing mishandled absolute paths. Also fixed along
  the way: the notes rule-based planner regex did not span
  newlines, so a note's body was lost; `POST /tasks` and the
  scheduler now map a hit cap to 429 / defer-one-hour instead of
  a generic 503; the Phase 2/3 tests' "notes connect → 503"
  assertions were updated now that notes is implemented; the old
  `test_health` assertion was updated for the new health shape;
  `@app.on_event` was replaced with a lifespan handler.
- **NOT verified:** real OpenRouter calls (no API key exists in
  this environment and none was created or requested — the stub
  server stands in); real Gmail/IMAP, CalDAV/S3, or push delivery
  (interfaces only); the Postgres backup/restore path (scripts
  need `pg_dump`/`psql` or `docker compose exec postgres`, neither
  available here); Docker Compose stack; one week of real-device
  internal testing.

## Verification (web frontend, 2026-12-01 → 2026-12-04)

- `tsc -b` passes; the production build is 53 modules, gzip JS ~68.8KB +
  CSS ~7.0KB (before the muse navigation alignment).
- Three viewport widths checked — 375 / 768 / 1440 — with no horizontal
  overflow and no console errors. Toast, focus rings, error states, drawer,
  stop-generation and resend were all exercised for real, not just compiled.
- A signed release APK was produced from the Capacitor project and verified.
- **Not verified:** the APK on a physical device; real-device touch target
  sizes; the muse-aligned five-icon nav / left drawer / feed / ideas / goals
  pages under a real backend (the alignment commit landed last and was built,
  but not walked through end-to-end).
