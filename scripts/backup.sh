#!/usr/bin/env bash
#
# Back up a running SMART CoMM-R instance: the database and the media bucket.
#
#     ./scripts/backup.sh /opt/commr-backups
#
# Produces <destination>/<UTC timestamp>/{db.dump, media/, manifest.txt}. Safe to run
# from cron and safe to run while the instance is serving — `pg_dump` takes a
# consistent snapshot, and media objects are content-addressed and never rewritten in
# place (P-ADR-008), so a mirror taken alongside it cannot tear.
#
# What is NOT here, deliberately: `envs/.env`. Secrets in the same store as the data
# they protect is how one stolen backup becomes a full compromise. Back it up
# separately, somewhere with different access.
set -euo pipefail

DESTINATION="${1:-}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
PROJECT="${COMPOSE_PROJECT:-}"
compose() { docker compose ${PROJECT:+-p "$PROJECT"} -f "$COMPOSE_FILE" "$@"; }

if [ -z "$DESTINATION" ]; then
  echo "usage: $0 <backup-directory>" >&2
  exit 64
fi

STAMP="$(date -u +%Y%m%d-%H%M%S)"
TARGET="$DESTINATION/$STAMP"
mkdir -p "$TARGET/media"

echo "· database → $TARGET/db.dump"
# -Fc (custom format): compressed, and restorable table-by-table if it ever matters.
compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$TARGET/db.dump"

# The bundled DHIS2 middleware's staging database (phase 58, `--profile dhis2`), when
# it exists: its mapping catalogue and publish ledger are not rebuildable from ours.
MIDDLEWARE_DB="${DHIS2_MIDDLEWARE_DB:-commr_middleware}"
if compose exec -T db sh -c "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -tAc \"SELECT 1 FROM pg_database WHERE datname='$MIDDLEWARE_DB'\"" | grep -q 1; then
  echo "· middleware database → $TARGET/middleware.dump"
  compose exec -T db sh -c "pg_dump -U \"\$POSTGRES_USER\" -d $MIDDLEWARE_DB -Fc" > "$TARGET/middleware.dump"
fi

echo "· media → $TARGET/media"
compose run --rm --entrypoint /bin/sh -v "$(cd "$TARGET" && pwd)/media:/backup" minio-init -c '
  until mc alias set local http://minio:9000 "$MINIO_ACCESS_KEY" "$MINIO_SECRET_KEY" >/dev/null 2>&1; do sleep 1; done
  mc mirror --overwrite --quiet "local/$MINIO_BUCKET" /backup
' >/dev/null

{
  echo "instance:   $(hostname)"
  echo "taken_utc:  $STAMP"
  echo "release:    $(git -C "$(dirname "$0")/.." describe --tags --always 2>/dev/null || echo unknown)"
  echo "db_bytes:   $(wc -c < "$TARGET/db.dump")"
  echo "media_files:$(find "$TARGET/media" -type f | wc -l | tr -d ' ')"
  echo
  echo "Restore with: ./scripts/restore.sh $TARGET"
} > "$TARGET/manifest.txt"

cat "$TARGET/manifest.txt"
echo "✓ backup complete: $TARGET"
