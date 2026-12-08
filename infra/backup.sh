#!/usr/bin/env bash
# Lumen backup — Phase 4 (plan p11).
#
# Creates a timestamped backup archive:
#   <BACKUP_DIR>/lumen-backup-<UTC-timestamp>.tar.gz
# containing:
#   - database dump  (Postgres: pg_dump; SQLite fallback: the db file)
#   - drive/         (user files under DRIVE_ROOT)
#   - notes/         (user markdown notes under NOTES_ROOT)
#   - manifest.json  (what is inside, when it was taken)
#
# Usage:
#   BACKUP_DIR=./backups DATABASE_URL=... DRIVE_ROOT=... NOTES_ROOT=... ./infra/backup.sh
# In Compose, run from the host with the same env the api uses
# (see .env); the script uses `docker compose exec postgres pg_dump`
# when DATABASE_URL points at the Compose postgres service, and
# plain pg_dump otherwise. No cloud, no third party: the archive
# stays on the machine (copy it off-site yourself).
#
# Retention: archives older than BACKUP_RETENTION_DAYS (default 7)
# are pruned at the end of a successful run.
#
# Restore drill: see infra/restore.sh and README § "Backup &
# restore drill". A backup that has never been restored is not a
# backup — run the drill before you need it.
set -euo pipefail

# Windows 上（Git Bash / MSYS）环境变量里常是 "D:\path\..." 这种形式：
# - GNU tar 会把 "D:" 当成远程主机（Cannot connect to D: resolve failed）
# - find / cp 也不认反斜杠路径
# 统一转成 /d/path 再交给工具。Linux / macOS 上 cygpath 不存在，原样返回。
to_posix() {
  case "$1" in
    [A-Za-z]:[\\/]*)
      if command -v cygpath >/dev/null 2>&1; then cygpath -u "$1"; else printf '%s' "$1"; fi
      ;;
    *) printf '%s' "$1" ;;
  esac
}

BACKUP_DIR="$(to_posix "${BACKUP_DIR:-./backups}")"
DATABASE_URL="${DATABASE_URL:-postgresql+psycopg2://lumen:lumen@localhost:5432/lumen}"
DRIVE_ROOT="$(to_posix "${DRIVE_ROOT:-./data/drive}")"
NOTES_ROOT="$(to_posix "${NOTES_ROOT:-./data/notes}")"
BACKUP_RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-7}"

TS="$(date -u +%Y%m%dT%H%M%SZ)"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$BACKUP_DIR" "$STAGE/drive" "$STAGE/notes"

DB_KIND="postgres"
DB_FILE="lumen.sql"
if [[ "$DATABASE_URL" == sqlite* ]]; then
  DB_KIND="sqlite"
  DB_FILE="lumen.db"
  # sqlite:///path or sqlite:////abs/path — strip the scheme, keep the path.
  # After "sqlite://": "//abs/..." is absolute, "/rel/..." is relative.
  _REST="${DATABASE_URL#sqlite://}"
  case "$_REST" in
    //*) DB_PATH="$_REST" ;;
    /*)  DB_PATH="${_REST#/}" ;;
    *)   DB_PATH="$_REST" ;;
  esac
  DB_PATH="$(to_posix "$DB_PATH")"
  if [ ! -f "$DB_PATH" ]; then
    echo "backup: SQLite database file not found: $DB_PATH" >&2
    exit 1
  fi
  # Copy under a lock-free best effort: SQLite is single-writer in
  # this deployment; for a live Postgres deployment use pg_dump below.
  cp "$DB_PATH" "$STAGE/$DB_FILE"
else
  # Postgres: pg_dump with the same connection string the API uses.
  # In Compose, prefer the container's pg_dump so the host needs
  # no Postgres client installed.
  if command -v docker >/dev/null 2>&1 && docker compose ps postgres >/dev/null 2>&1; then
    docker compose exec -T postgres pg_dump -U "${POSTGRES_USER:-lumen}" -d "${POSTGRES_DB:-lumen}" > "$STAGE/$DB_FILE"
  elif command -v pg_dump >/dev/null 2>&1; then
    # Strip the SQLAlchemy driver (+psycopg2) for the CLI tools.
    PG_URL="${DATABASE_URL/+psycopg2/}"
    pg_dump "$PG_URL" -f "$STAGE/$DB_FILE"
  else
    echo "backup: neither 'docker compose' (postgres service) nor pg_dump is available" >&2
    exit 1
  fi
fi

# User files (drive + notes). Missing dirs are fine (no users yet).
[ -d "$DRIVE_ROOT" ] && cp -a "$DRIVE_ROOT/." "$STAGE/drive/" || true
[ -d "$NOTES_ROOT" ] && cp -a "$NOTES_ROOT/." "$STAGE/notes/" || true

cat > "$STAGE/manifest.json" <<EOF
{"service": "lumen", "created_at": "$TS", "database": "$DB_KIND", "includes": ["database", "drive", "notes"]}
EOF

ARCHIVE="$BACKUP_DIR/lumen-backup-$TS.tar.gz"
tar -czf "$ARCHIVE" -C "$STAGE" .

# 备份里是全部用户的全部数据（数据库 dump + drive + notes），明文落盘等于把
# "本地优先"的隐私卖点在备份环节丢掉。设置 BACKUP_AGE_RECIPIENT 就会用 age
# 加密（age 是单二进制、无密钥服务器的对称/公钥加密工具）：
#   BACKUP_AGE_RECIPIENT=age1... ./infra/backup.sh
# 解密：age -d -i key.txt lumen-backup-*.tar.gz.age | tar -xzf -
if [ -n "${BACKUP_AGE_RECIPIENT:-}" ]; then
  if ! command -v age >/dev/null 2>&1; then
    echo "BACKUP_AGE_RECIPIENT 已设置但找不到 age 命令；请先安装 age 或取消该变量" >&2
    exit 1
  fi
  age -r "$BACKUP_AGE_RECIPIENT" -o "$ARCHIVE.age" "$ARCHIVE"
  shred -u "$ARCHIVE" 2>/dev/null || rm -f "$ARCHIVE"
  ARCHIVE="$ARCHIVE.age"
  echo "Backup encrypted → $ARCHIVE"
fi
echo "backup written: $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"

# Retention: prune archives older than BACKUP_RETENTION_DAYS.
# 同时匹配明文与加密备份（age 产物是 .tar.gz.age）
find "$BACKUP_DIR" -maxdepth 1 \( -name 'lumen-backup-*.tar.gz' -o -name 'lumen-backup-*.tar.gz.age' \) -type f -mtime "+$BACKUP_RETENTION_DAYS" -delete || true
echo "backup done."
