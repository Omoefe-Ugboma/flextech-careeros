#!/usr/bin/env bash
# Check a second copy of an encrypted backup, where it is now.
#   bash deploy/check-backup-copy.sh <folder with the originals> <folder with the copy>
# Run it in your own terminal: it asks for the backup passphrase, and never
# prints or saves it. It only reads both folders. It checks the newest
# original: same checksum, opens with the passphrase, holds a complete table
# list. Only "SECOND COPY VERIFIED" means the copy can be relied on.
# Needs: Git Bash (with gpg) and Docker.
set -euo pipefail
export MSYS_NO_PATHCONV=1
IMAGE=pgvector/pgvector:pg18
[ $# -eq 2 ] && [ -d "$1" ] && [ -d "$2" ] || { echo "usage: check-backup-copy.sh <originals> <copy>"; exit 2; }
FROM=$(cd "$1" && pwd -P); TO=$(cd "$2" && pwd -P); PASS=""; DONE=""
trap 'unset PASS; [ -n "$DONE" ] || echo "SECOND COPY NOT VERIFIED: do not deploy"' EXIT
[ "$FROM" != "$TO" ] || { echo "both folders are the same"; exit 2; }
FILE=$(cd "$FROM" && ls -1 prod-*.dump.gpg | sort | tail -1); NAME=${FILE%.dump.gpg}
echo "1/3 $NAME: files present and checksum equal to the original's"
for part in dump.gpg dump.gpg.sha256 manifest.json; do [ -f "$TO/$NAME.$part" ] || { echo "missing in the copy: $NAME.$part"; exit 1; }; done
WANT=$(cut -c1-64 "$FROM/$NAME.dump.gpg.sha256"); GOT=$(sha256sum < "$TO/$NAME.dump.gpg" | cut -c1-64)
[ "$WANT" = "$GOT" ] || { echo "the checksum differs"; exit 1; }
cmp -s "$FROM/$NAME.manifest.json" "$TO/$NAME.manifest.json" || { echo "the manifest differs"; exit 1; }
echo "    $GOT"
IFS= read -rsp "Backup passphrase: " PASS; echo
echo "2/3 the copy opens with this passphrase"
TABLES=$(gpg --batch --quiet --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 --decrypt "$TO/$NAME.dump.gpg" 3< <(printf '%s' "$PASS") |
  docker run -i --rm --network none "$IMAGE" pg_restore --list | grep -c ' TABLE DATA ')
echo "3/3 it holds data for $TABLES tables"
[ "$TABLES" -gt 0 ]
DONE=1
echo "SECOND COPY VERIFIED: $FILE"
