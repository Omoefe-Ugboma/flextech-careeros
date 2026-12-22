#!/usr/bin/env bash
# Release-day production backup: read-only dump, then a restore test.
#   bash deploy/backup-production.sh <output folder outside the repository>
# Needs: Git Bash, Docker, a signed-in Fly CLI, backend/.venv.
# The connection string is never printed or written to disk. Any failure
# stops the script; only "BACKUP VERIFIED" means the backup can be used.
set -euo pipefail
export MSYS_NO_PATHCONV=1
APP=careeros-demo
IMAGE=pgvector/pgvector:pg18
[ $# -eq 1 ] && [ -d "$1" ] || { echo "usage: backup-production.sh <existing output folder>"; exit 2; }
ROOT=$(cd "$(dirname "$0")/.." && pwd -W 2>/dev/null || pwd)
OUT=$(cd "$1" && pwd -W 2>/dev/null || pwd)
case "$OUT/" in "$ROOT"/*) echo "refused: the output folder is inside the repository"; exit 2 ;; esac
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
NAME=prod-$(date -u +%Y%m%dT%H%M%SZ); DB=backup-check-$$; URL=""
mask() { sed -E 's#postgres(ql)?(\+psycopg)?://[^ ]*#[connection hidden]#g; s#npg_[A-Za-z0-9]+#[hidden]#g'; }
trap 'docker rm -f "$DB" >/dev/null 2>&1 || true; unset URL PW' EXIT
trap 'echo "BACKUP FAILED at line $LINENO: do not deploy"' ERR
# verify_restore reads only the URL it is given; these keep local .env files out.
verify() { (cd "$ROOT/backend" && CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=test "$PY" -m scripts.verify_restore "$@" 2>&1 | mask); }

curl -fsS -m 60 "https://$APP.fly.dev/health" >/dev/null   # wakes the machine
URL=$(fly ssh console -a "$APP" -C "printenv ALEMBIC_DATABASE_URL" 2>/dev/null | tr -d '\r' | grep -E '^postgres' | sed -E 's/[[:space:]]+$//; s#^postgresql\+psycopg://#postgresql://#')
[ -n "$URL" ]
echo "1/5 manifest"; SOURCE_DB_URL=$URL verify manifest --url-env SOURCE_DB_URL --out "$OUT/$NAME.manifest.json"
echo "2/5 dump"
printf '%s\n' "$URL" | docker run -i --rm -v "$OUT:/out" "$IMAGE" sh -ec '
  read -r U; export PGOPTIONS="-c default_transaction_read_only=on"
  psql "$U" -v ON_ERROR_STOP=1 -Atc "select now(), pg_current_wal_lsn(), (select version_num from alembic_version)" > "/out/$0.meta"
  pg_dump "$U" --format=custom --no-owner --no-privileges --file="/out/$0.dump"' "$NAME" 2>&1 | mask
URL=""
echo "3/5 checksum"; (cd "$OUT" && sha256sum "$NAME.dump" > "$NAME.dump.sha256" && sha256sum -c "$NAME.dump.sha256")
echo "4/5 restore into a throwaway database"
PW=$("$PY" -c 'import secrets; print(secrets.token_hex(16))')
POSTGRES_PASSWORD=$PW docker run -d --name "$DB" -e POSTGRES_PASSWORD -p 127.0.0.1::5432 --tmpfs /var/lib/postgresql:rw,size=2g -v "$OUT:/in:ro" "$IMAGE" >/dev/null
for _ in $(seq 60); do docker exec "$DB" pg_isready -q -h 127.0.0.1 -U postgres && break; sleep 1; done
docker exec "$DB" createdb -U postgres restored
docker exec "$DB" pg_restore -U postgres -d restored --no-owner --exit-on-error "/in/$NAME.dump"
PORT=$(docker port "$DB" 5432/tcp | head -1 | sed 's/.*://')
echo "5/5 compare with production"
RESTORED_DB_URL="postgresql://postgres:$PW@127.0.0.1:$PORT/restored" verify verify --url-env RESTORED_DB_URL --manifest "$OUT/$NAME.manifest.json"
cat "$OUT/$NAME.meta"
echo "BACKUP VERIFIED: $NAME.dump"
