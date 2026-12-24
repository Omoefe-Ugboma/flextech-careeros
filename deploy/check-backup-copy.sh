#!/usr/bin/env bash
# Check a second copy of an encrypted backup, where it is now.
#   bash deploy/check-backup-copy.sh <folder with the originals> <folder with the copy>
# Run it in your own terminal: it asks for the backup passphrase, and never
# prints or saves it. It only reads both folders. It checks the newest
# original: same checksum, opens with the passphrase, and restores (in memory,
# without swap) to exactly what its manifest says. Only "SECOND COPY VERIFIED" means the copy can be relied on.
# Needs: Git Bash (with gpg), Docker and backend/.venv.
set -euo pipefail
export MSYS_NO_PATHCONV=1
IMAGE=pgvector/pgvector:pg18
[ $# -eq 2 ] && [ -d "$1" ] && [ -d "$2" ] || { echo "usage: check-backup-copy.sh <originals> <copy>"; exit 2; }
FROM=$(cd "$1" && pwd -P); TO=$(cd "$2" && pwd -P); PASS=""; PW=""; DONE=""; DB=copy-check-$$
ROOT=$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
trap 'docker rm -f "$DB" >/dev/null 2>&1 || true; unset PASS PW; [ -n "$DONE" ] || echo "SECOND COPY NOT VERIFIED: do not deploy"' EXIT
[ "$FROM" != "$TO" ] || { echo "both folders are the same"; exit 2; }
FILE=$(cd "$FROM" && ls -1 prod-*.dump.gpg | sort | tail -1); NAME=${FILE%.dump.gpg}
echo "1/3 $NAME: files present and checksum equal to the original's"
for part in dump.gpg dump.gpg.sha256 manifest.json; do [ -f "$TO/$NAME.$part" ] || { echo "missing in the copy: $NAME.$part"; exit 1; }; done
WANT=$(cut -c1-64 "$FROM/$NAME.dump.gpg.sha256"); GOT=$(sha256sum < "$TO/$NAME.dump.gpg" | cut -c1-64)
[ "$WANT" = "$GOT" ] || { echo "the checksum differs"; exit 1; }
cmp -s "$FROM/$NAME.manifest.json" "$TO/$NAME.manifest.json" || { echo "the manifest differs"; exit 1; }
echo "    $GOT"
IFS= read -rsp "Backup passphrase: " PASS; echo
echo "2/3 decrypt the copy and restore it in memory"
PW=$("$PY" -c 'import secrets; print(secrets.token_hex(16))' | tr -d '\r')
POSTGRES_PASSWORD=$PW docker run -d --name "$DB" -e POSTGRES_PASSWORD -p 127.0.0.1::5432 --memory 2g --memory-swap 2g --tmpfs /var/lib/postgresql:rw,size=1g "$IMAGE" >/dev/null
for _ in $(seq 60); do docker exec "$DB" pg_isready -q -h 127.0.0.1 -U postgres && break; sleep 1; done
docker exec "$DB" createdb -U postgres restored
gpg --batch --quiet --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 --decrypt "$TO/$NAME.dump.gpg" 3< <(printf '%s' "$PASS") |
  docker exec -i "$DB" pg_restore -U postgres -d restored --no-owner --exit-on-error
unset PASS
echo "3/3 compare the restored copy with its manifest"
PORT=$(docker port "$DB" 5432/tcp | head -1 | tr -d '\r' | sed 's/.*://')
MANIFEST=$(cd "$TO" && { pwd -W 2>/dev/null || pwd; })/$NAME.manifest.json
(cd "$ROOT/backend" && COPY_DB_URL="postgresql://postgres:$PW@127.0.0.1:$PORT/restored" CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=test \
  "$PY" "$ROOT/deploy/compare_with_backup.py" --url-env COPY_DB_URL --manifest "$MANIFEST")
DONE=1
echo "SECOND COPY VERIFIED: $FILE"
