#!/usr/bin/env bash
# Release-day production backup, encrypted before it reaches the disk.
#   bash deploy/backup-production.sh <output folder outside the repository>
# Run it in your own terminal: it asks for a passphrase that you choose.
# Keep that passphrase in a password manager. Without it the backup is lost.
#
# Needs: Git Bash (with gpg), Docker, a signed-in Fly CLI, backend/.venv.
# The dump goes from pg_dump straight into gpg; only the encrypted file is
# written. The restore test decrypts THAT file into an in-memory database
# with container swap off. The connection string and the passphrase are never
# printed or written. Only "BACKUP VERIFIED" means the backup can be used.
set -euo pipefail
export MSYS_NO_PATHCONV=1 PGCONNECT_TIMEOUT=30
APP=careeros-demo
IMAGE=pgvector/pgvector:pg18
[ $# -eq 1 ] && [ -d "$1" ] || { echo "usage: backup-production.sh <existing output folder>"; exit 2; }
ROOT=$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })
OUT=$(cd "$1" && { pwd -W 2>/dev/null || pwd; })
case "$OUT/" in "$ROOT"/*) echo "refused: the output folder is inside the repository"; exit 2 ;; esac
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
NAME=prod-$(date -u +%Y%m%dT%H%M%SZ); DB=backup-check-$$; FILE="$OUT/$NAME.dump.gpg"; URL=""; PASS=""; AGAIN=""; PW=""; DONE=""
cleanup() {
  docker rm -f "$DB" >/dev/null 2>&1 || true
  unset URL PASS AGAIN PW
  if [ -z "$DONE" ]; then
    [ ! -e "$FILE" ] || mv "$FILE" "$FILE.unverified"
    echo "BACKUP FAILED: do not deploy"
  fi
}
trap cleanup EXIT
mask() { sed -E 's#postgres(ql)?(\+psycopg)?://[^ ]*#[connection hidden]#g; s#npg_[A-Za-z0-9]+#[hidden]#g'; }
# verify_restore reads only the URL it is given; these keep local .env files out.
verify() { (cd "$ROOT/backend" && CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=test "$PY" -m scripts.verify_restore "$@" 2>&1 | mask); }
crypt() { gpg --batch --quiet --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 "$@" 3< <(printf '%s' "$PASS"); }

IFS= read -rsp "Backup passphrase (16 characters or more): " PASS; echo
IFS= read -rsp "Type it again: " AGAIN; echo
[ "$PASS" = "$AGAIN" ] || { echo "the passphrases differ"; exit 2; }
[ ${#PASS} -ge 16 ] || { echo "the passphrase is too short"; exit 2; }

if [ -n "${BACKUP_TEST_URL:-}" ]; then
  echo "TEST SOURCE: this is not a production backup"; URL=$BACKUP_TEST_URL
else
  curl -fsS -m 60 "https://$APP.fly.dev/health" >/dev/null # wakes the machine
  URL=$(fly ssh console -a "$APP" -C "printenv ALEMBIC_DATABASE_URL" 2>/dev/null | tr -d '\r' | grep -E '^postgres' | sed -E 's/[[:space:]]+$//; s#^postgresql\+psycopg://#postgresql://#')
fi
[ -n "$URL" ]
echo "1/5 manifest (counts only, no personal data)"
SOURCE_DB_URL=$URL verify manifest --url-env SOURCE_DB_URL --out "$OUT/$NAME.manifest.json"
echo "2/5 dump, encrypted as it is read"
printf '%s\n' "$URL" | docker run -i --rm -e PGCONNECT_TIMEOUT --network "${BACKUP_TEST_NETWORK:-bridge}" "$IMAGE" sh -ec '
  read -r U; export PGOPTIONS="-c default_transaction_read_only=on"
  exec pg_dump "$U" --format=custom --no-owner --no-privileges' 2> >(mask >&2) |
  crypt --symmetric --cipher-algo AES256 --output "$FILE"
URL=""
echo "3/5 checksum of the encrypted file"
(cd "$OUT" && sha256sum "$NAME.dump.gpg" > "$NAME.dump.gpg.sha256" && sha256sum -c "$NAME.dump.gpg.sha256")
echo "4/5 decrypt and restore in memory"
PW=$("$PY" -c 'import secrets; print(secrets.token_hex(16))' | tr -d '\r')
POSTGRES_PASSWORD=$PW docker run -d --name "$DB" -e POSTGRES_PASSWORD -p 127.0.0.1::5432 --memory 2g --memory-swap 2g --tmpfs /var/lib/postgresql:rw,size=1g "$IMAGE" >/dev/null
for _ in $(seq 60); do docker exec "$DB" pg_isready -q -h 127.0.0.1 -U postgres && break; sleep 1; done
docker exec "$DB" createdb -U postgres restored
crypt --decrypt "$FILE" | docker exec -i "$DB" pg_restore -U postgres -d restored --no-owner --exit-on-error
PORT=$(docker port "$DB" 5432/tcp | head -1 | tr -d '\r' | sed 's/.*://')
echo "5/5 compare with the source"
RESTORED_DB_URL="postgresql://postgres:$PW@127.0.0.1:$PORT/restored" verify verify --url-env RESTORED_DB_URL --manifest "$OUT/$NAME.manifest.json"
DONE=1
echo "BACKUP VERIFIED: $NAME.dump.gpg (UTC time in the name)"
