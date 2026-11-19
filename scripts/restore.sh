#!/usr/bin/env bash
#
# Restore a SMART CoMM-R backup taken by scripts/backup.sh.
#
#     ./scripts/restore.sh /opt/commr-backups/20260730-021500
#
# Destructive by design: it drops the existing database. It stops the application
# containers first so nothing writes mid-restore, and starts them again afterwards —
# `migrate` runs on start, which is a no-op restoring into the same release and the
# correct thing restoring into a newer one.
#
# Rehearse this on a staging host *before* you need it. A backup that has never been
# restored is a hope, not a backup (SAD §8.3).
set -euo pipefail

SOURCE="${1:-}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
PROJECT="${COMPOSE_PROJECT:-}"
compose() { docker compose ${PROJECT:+-p "$PROJECT"} -f "$COMPOSE_FILE" "$@"; }

if [ -z "$SOURCE" ] || [ ! -f "$SOURCE/db.dump" ]; then
  echo "usage: $0 <backup-directory>   (must contain db.dump)" >&2
  exit 64
fi

if [ -z "${COMMR_RESTORE_YES:-}" ]; then
  printf 'This DROPS the current database and overwrites media. Type the instance name to continue: '
  read -r confirmation
  [ "$confirmation" = "$(hostname)" ] || { echo "aborted"; exit 1; }
fi

echo "· stopping the application (db, redis and minio stay up)"
compose stop web worker scheduler >/dev/null

echo "· restoring the database from $SOURCE/db.dump"
compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" --if-exists --force "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges' < "$SOURCE/db.dump"

if [ -d "$SOURCE/media" ]; then
  echo "· restoring media"
  compose run --rm --entrypoint /bin/sh -v "$(cd "$SOURCE" && pwd)/media:/backup:ro" minio-init -c '
    until mc alias set local http://minio:9000 "$MINIO_ACCESS_KEY" "$MINIO_SECRET_KEY" >/dev/null 2>&1; do sleep 1; done
    mc mb --ignore-existing "local/$MINIO_BUCKET" >/dev/null
    mc mirror --overwrite --quiet /backup "local/$MINIO_BUCKET"
  ' >/dev/null
fi

echo "· starting the application (migrations run on boot)"
compose up -d web worker scheduler >/dev/null

echo "✓ restore complete. Sign in and check a record you recognise before calling it done."
