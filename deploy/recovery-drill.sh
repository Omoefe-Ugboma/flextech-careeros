#!/usr/bin/env bash
# Recovery drill, database part: restore the newest encrypted production
# backup into a NEW, EMPTY Neon database, prove that it matches, create the
# restricted role there, and hand the connections to a TEMPORARY Fly app.
#   bash deploy/recovery-drill.sh <backup folder> <temporary Fly app, careeros-drill-...>
# Run it in your own terminal. It asks for the new database's connection and
# the backup passphrase, and never prints or saves either. Production is not
# contacted: a database that holds any table is refused, and so is any app
# whose name does not start with careeros-drill-.
# Only "DATABASE RECOVERED" is a pass. docs/deployment/recovery-drill.md
set -euo pipefail
export MSYS_NO_PATHCONV=1 PGCONNECT_TIMEOUT=30
IMAGE=pgvector/pgvector:pg18
[ $# -eq 2 ] && [ -d "$1" ] || { echo "usage: recovery-drill.sh <backup folder> <careeros-drill-...>"; exit 2; }
FROM=$(cd "$1" && { pwd -W 2>/dev/null || pwd; }); APP=$2; TARGET=""; PASS=""; LINE=""; DONE=""
case "$APP" in careeros-drill-*) ;; *) echo "refused: the app's name must start with careeros-drill-"; exit 2 ;; esac
trap 'unset TARGET PASS LINE JWT; [ -n "$DONE" ] || echo "DRILL FAILED"' EXIT
ROOT=$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
FILE=$(cd "$FROM" && ls -1 prod-*.dump.gpg | sort | tail -1); NAME=${FILE%.dump.gpg}; NET=${DRILL_TEST_NETWORK:-bridge}
[ "$(cut -c1-64 "$FROM/$FILE.sha256")" = "$(sha256sum < "$FROM/$FILE" | cut -c1-64)" ] || { echo "the backup's checksum differs"; exit 1; }
echo "backup: $NAME"
IFS= read -rsp "New Neon database, direct owner connection (postgresql://...): " TARGET; echo
case "$TARGET" in *-pooler*) echo "refused: use the direct connection, not the pooled one"; exit 2 ;; postgresql://*) ;; *) echo "refused: it must start with postgresql://"; exit 2 ;; esac
export TARGET
TABLES=$(docker run --rm -e TARGET --network "$NET" "$IMAGE" sh -c 'psql "$TARGET" -Atc "select count(*) from pg_class c join pg_namespace n on n.oid=c.relnamespace where c.relkind in ('"'r','p'"') and n.nspname not in ('"'pg_catalog','information_schema'"')"' | tr -d '\r')
[ "$TABLES" = 0 ] || { echo "refused: that database is not empty, or could not be read"; exit 1; }
IFS= read -rsp "Backup passphrase: " PASS; echo
START=$(date +%s)
echo "1/3 restore"
gpg --batch --quiet --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 --decrypt "$FROM/$FILE" 3< <(printf '%s' "$PASS") |
  docker run -i --rm -e TARGET --network "$NET" "$IMAGE" sh -c 'pg_restore -d "$TARGET" --no-owner --no-comments --exit-on-error --single-transaction'
unset PASS
echo "    $(($(date +%s) - START)) seconds"
echo "2/3 compare with the backup's manifest"
HERE=${DRILL_TEST_URL:-$TARGET}
(cd "$ROOT/backend" && HERE="$HERE" CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=test "$PY" "$ROOT/deploy/compare_with_backup.py" --url-env HERE --manifest "$FROM/$NAME.manifest.json")
echo "3/3 restricted role, and connections for $APP"
OWNER=${HERE/postgresql:/postgresql+psycopg:}
LINE=$(cd "$ROOT/backend" && CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=development JWT_SECRET_KEY=not-used-by-this-command-0000000000000000 \
  ALEMBIC_DATABASE_URL="$OWNER" DATABASE_URL="$OWNER" "$PY" -m scripts.database_role create | tr -d '\r')
JWT=$("$PY" -c 'import secrets; print(secrets.token_urlsafe(48))' | tr -d '\r')
give() { if [ -n "${DRILL_TEST_URL:-}" ]; then sed -E 's/=.*/=(set)/'; else fly secrets import --stage --app "$APP" >/dev/null; fi; }
printf '%s\nALEMBIC_DATABASE_URL=%s\nJWT_SECRET_KEY=%s\n' "$LINE" "$OWNER" "$JWT" | give
unset OWNER HERE
DONE=1
echo "DATABASE RECOVERED: $NAME in $(($(date +%s) - START)) seconds. $APP has its connections; nothing is running yet."
