#!/usr/bin/env sh
# Back up the PostgreSQL database and uploaded documents. Run from the project root (where docker-compose.yml is).
# Example cron (daily 02:00):  0 2 * * * cd /opt/pharma && ./scripts/backup.sh >> backups/backup.log 2>&1
set -eu
KEEP_DAYS="${KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d_%H%M%S)"
mkdir -p backups
docker compose exec -T db pg_dump -U pharma -d pharma --format=custom > "backups/db_${STAMP}.dump"
docker compose exec -T backend tar -C /data -czf - uploads > "backups/uploads_${STAMP}.tar.gz"
# Refuse to call it a success if a file is empty
[ -s "backups/db_${STAMP}.dump" ] && [ -s "backups/uploads_${STAMP}.tar.gz" ] || { echo "Backup failed (empty file)"; exit 1; }
find backups -type f \( -name 'db_*.dump' -o -name 'uploads_*.tar.gz' \) -mtime +"$KEEP_DAYS" -delete
echo "Backup OK: backups/db_${STAMP}.dump, backups/uploads_${STAMP}.tar.gz"
