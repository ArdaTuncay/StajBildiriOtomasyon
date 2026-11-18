#!/usr/bin/env bash
# GitHub'daki son sürümü çekip botu yeniden başlatır:   bash deploy/update.sh
set -euo pipefail
cd "$(dirname "$0")/.."

git pull --ff-only
docker compose up -d --build
docker image prune -f >/dev/null
docker compose ps
echo "Son loglar:"
docker compose logs --tail 20
