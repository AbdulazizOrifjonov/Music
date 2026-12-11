#!/usr/bin/env bash
# Avtomatik ishlarni yoqadi (bir marta ishlatiladi, qayta ishlatsa ham ikki marta yozilmaydi):
#   har kuni 22:30 UTC (Toshkent: 03:30) — bazaning zaxira nusxasi;
#   har dushanba 23:00 UTC (Toshkent: seshanba 04:00) — yt-dlp va gallery-dl'ni yangilash.
set -euo pipefail
dir="$(cd "$(dirname "$0")/.." && pwd)"
{
  crontab -l 2>/dev/null | grep -v "# hammasi-bittada" || true
  echo "30 22 * * * bash $dir/scripts/backup.sh >> $dir/logs/cron.log 2>&1 # hammasi-bittada"
  echo "0 23 * * 1 bash $dir/scripts/update.sh >> $dir/logs/cron.log 2>&1 # hammasi-bittada"
} | crontab -
echo "Avtomatik ishlar yoqildi:"
crontab -l | grep "# hammasi-bittada"
