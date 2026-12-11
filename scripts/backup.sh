#!/usr/bin/env bash
# Har kuni (cron): bazaning zaxira nusxasi data/backups/ ga yoziladi, oxirgi 14 tasi qoladi.
# Qo'lda ham ishlatsa bo'ladi: bash scripts/backup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
echo "=== $(date '+%F %T') zaxira nusxa"
docker compose exec -T bot python -m bot.backup
