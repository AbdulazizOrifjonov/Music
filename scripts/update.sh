#!/usr/bin/env bash
# Haftada bir (cron): yt-dlp va gallery-dl'ni yangilab, botni qayta ishga tushiradi.
# Qo'lda ham ishlatsa bo'ladi: bash scripts/update.sh
set -euo pipefail
cd "$(dirname "$0")/.."
echo "=== $(date '+%F %T') yangilash boshlandi"
docker compose build --pull --build-arg TOOLS_DATE="$(date +%F)"
docker compose up -d
docker image prune -f
echo "=== $(date '+%F %T') yangilash tugadi"
