#!/usr/bin/env bash
# Veritabanının tutarlı bir kopyasını backups/ klasörüne alır:   bash deploy/backup.sh
# Son 14 yedek tutulur. Günlük yedek için:  crontab -e  →
#   30 4 * * * cd /home/ubuntu/StajBildiriOtomasyon && bash deploy/backup.sh >/dev/null 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."

mkdir -p backups
stamp=$(date +%Y%m%d-%H%M)
# SQLite'ın kendi yedekleme API'si: bot çalışırken bile tutarlı kopya alır
docker compose exec -T stajbot python -c "
import sqlite3
src = sqlite3.connect('/app/var/stajbot.db')
dst = sqlite3.connect('/app/var/backup.db')
src.backup(dst); dst.close(); src.close()
"
docker compose cp stajbot:/app/var/backup.db "backups/stajbot-${stamp}.db"
docker compose exec -T stajbot rm -f /app/var/backup.db
ls -1t backups/stajbot-*.db | tail -n +15 | xargs -r rm --
echo "Yedek: backups/stajbot-${stamp}.db"
