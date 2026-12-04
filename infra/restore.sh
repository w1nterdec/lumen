#!/usr/bin/env bash
# Lumen restore — Phase 4 (plan p11). The other half of infra/backup.sh.
#
# Usage:
#   DATABASE_URL=... DRIVE_ROOT=... NOTES_ROOT=... ./infra/restore.sh <archive.tar.gz>
#
# What it does:
#   - SQLite: replaces the database file with the backed-up one.
#   - Postgres: restores the pg_dump SQL into the database named by
#     DATABASE_URL (run `docker compose stop api worker` first, and
#     run this on an EMPTY database — the dump contains CREATE TABLE
#     statements; restoring over live data will fail on conflicts).
#   - drive/ + notes/: replaces the contents of DRIVE_ROOT and
#     NOTES_ROOT with the backed-up trees.
#
# DANGER: this overwrites live data. It is a drill / disaster-recovery
# tool, not a merge. Confirm the archive path before running.
set -euo pipefail

# 与 backup.sh 同款：Git Bash 下 tar 会把 "D:\..." 当成远程主机，统一转 POSIX 路径
to_posix() {
  case "$1" in
    [A-Za-z]:[\\/]*)
      if command -v cygpath >/dev/null 2>&1; then cygpath -u "$1"; else printf '%s' "$1"; fi
      ;;
    *) printf '%s' "$1" ;;
  esac
}

ARCHIVE="$(to_posix "${1:-}")"
if [ -z "$ARCHIVE" ] || [ ! -f "$ARCHIVE" ]; then
  echo "usage: $0 <lumen-backup-*.tar.gz>" >&2
  exit 1
fi

DATABASE_URL="${DATABASE_URL:-postgresql+psycopg2://lumen:lumen@localhost:5432/lumen}"
DRIVE_ROOT="$(to_posix "${DRIVE_ROOT:-./data/drive}")"
NOTES_ROOT="$(to_posix "${NOTES_ROOT:-./data/notes}")"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
tar -xzf "$ARCHIVE" -C "$STAGE"

MANIFEST="$STAGE/manifest.json"
if [ ! -f "$MANIFEST" ]; then
  echo "restore: not a Lumen backup (no manifest.json in archive)" >&2
  exit 1
fi
echo "restore: manifest: $(cat "$MANIFEST")"

if [ -f "$STAGE/lumen.db" ]; then
  _REST="${DATABASE_URL#sqlite://}"
  case "$_REST" in
    //*) DB_PATH="$_REST" ;;
    /*)  DB_PATH="${_REST#/}" ;;
    *)   DB_PATH="$_REST" ;;
  esac
  mkdir -p "$(dirname "$DB_PATH")"
  cp "$STAGE/lumen.db" "$DB_PATH"
  echo "restore: SQLite database replaced at $DB_PATH"
elif [ -f "$STAGE/lumen.sql" ]; then
  if command -v docker >/dev/null 2>&1 && docker compose ps postgres >/dev/null 2>&1; then
    docker compose exec -T postgres psql -U "${POSTGRES_USER:-lumen}" -d "${POSTGRES_DB:-lumen}" < "$STAGE/lumen.sql"
  elif command -v psql >/dev/null 2>&1; then
    PG_URL="${DATABASE_URL/+psycopg2/}"
    psql "$PG_URL" < "$STAGE/lumen.sql"
  else
    echo "restore: neither 'docker compose' (postgres service) nor psql is available" >&2
    exit 1
  fi
  echo "restore: Postgres database restored from lumen.sql"
else
  echo "restore: archive contains no database dump" >&2
  exit 1
fi

mkdir -p "$DRIVE_ROOT" "$NOTES_ROOT"
# Replace (not merge) the file trees with the backed-up ones.
rm -rf "$DRIVE_ROOT" "$NOTES_ROOT"
mkdir -p "$DRIVE_ROOT" "$NOTES_ROOT"
cp -a "$STAGE/drive/." "$DRIVE_ROOT/" 2>/dev/null || true
cp -a "$STAGE/notes/." "$NOTES_ROOT/" 2>/dev/null || true
echo "restore: drive -> $DRIVE_ROOT, notes -> $NOTES_ROOT"
echo "restore done. Restart the api + worker before using the service."
