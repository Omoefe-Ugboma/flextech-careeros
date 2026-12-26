#!/usr/bin/env bash
# Check an encrypted CV file backup, here or a downloaded copy of it.
#   bash deploy/check-cv-backup.sh <cvs-....tar.gpg>
# Run it in your own terminal: it asks for the backup passphrase and never
# prints or saves it. It writes nothing. The .sha256 file must be beside it.
# Only "CV BACKUP VERIFIED" means the file can be relied on.
set -euo pipefail
export MSYS_NO_PATHCONV=1
[ $# -eq 1 ] && [ -f "$1" ] && [ -f "$1.sha256" ] || { echo "usage: check-cv-backup.sh <file.tar.gpg>, with its .sha256 beside it"; exit 2; }
ROOT=$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
FILE=$(cd "$(dirname "$1")" && { pwd -W 2>/dev/null || pwd; })/$(basename "$1"); PASS=""; DONE=""
trap 'unset PASS; [ -n "$DONE" ] || echo "CV BACKUP NOT VERIFIED"' EXIT
echo "1/2 checksum"
[ "$(cut -c1-64 "$FILE.sha256")" = "$(sha256sum < "$FILE" | cut -c1-64)" ] || { echo "the checksum differs"; exit 1; }
IFS= read -rsp "Backup passphrase: " PASS; echo
[ -n "$PASS" ] || { echo "nothing was typed: this says nothing about the backup"; exit 2; }
echo "2/2 decrypt in memory and compare every file"
gpg --batch --quiet --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 --decrypt "$FILE" 3< <(printf '%s' "$PASS") |
  (cd "$ROOT/backend" && CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=test "$PY" -m scripts.cv_backup verify)
DONE=1
echo "CV BACKUP VERIFIED: $(basename "$FILE")"
