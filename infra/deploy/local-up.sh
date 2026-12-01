#!/usr/bin/env bash
# Phase 0 deploy helper — LOCAL ONLY. Does NOT deploy to Vultr or any cloud.
# Usage: ./infra/deploy/local-up.sh   (then see README for the curl checks)
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ ! -f .env ]; then
  echo "Missing .env — copy .env.example to .env and set JWT_SECRET first."
  exit 1
fi
docker compose up --build -d
echo "Lumen Phase 0 is up: http://127.0.0.1:8080 (via Caddy) / API http://127.0.0.1:8000 is internal-only"
docker compose ps
