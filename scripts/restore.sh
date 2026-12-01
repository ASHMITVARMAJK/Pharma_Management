#!/usr/bin/env sh
# Restore a database dump (and optionally uploads) made by backup.sh.
# Usage: ./scripts/restore.sh backups/db_YYYYMMDD_HHMMSS.dump [backups/uploads_YYYYMMDD_HHMMSS.tar.gz]
# WARNING: replaces current data. Test restores on a copy of the system before you need them.
set -eu
[ $# -ge 1 ] || { echo "usage: $0 <db.dump> [uploads.tar.gz]"; exit 1; }
printf 'This will OVERWRITE the current database. Type YES to continue: '
read -r ans; [ "$ans" = "YES" ] || { echo "aborted"; exit 1; }
docker compose exec -T db pg_restore -U pharma -d pharma --clean --if-exists --no-owner < "$1"
if [ $# -ge 2 ]; then docker compose exec -T backend tar -C /data -xzf - < "$2"; fi
echo "Restore complete. Restart the backend: docker compose restart backend"
