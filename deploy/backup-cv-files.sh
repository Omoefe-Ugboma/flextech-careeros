#!/usr/bin/env bash
# Backup of the uploaded CV files, encrypted before it reaches the disk.
#   bash deploy/backup-cv-files.sh <output folder outside the repository>
# Run it in your own terminal, right after deploy/backup-production.sh: that
# one holds the database, this one the files its rows refer to. It asks for a
# passphrase; without it the backup is lost.
#
# Needs: Git Bash (with gpg), a signed-in Fly CLI, backend/.venv, and a
# release that contains backend/scripts/cv_backup.py. Reads only. Nothing
# unencrypted is written; the check decrypts the finished file in memory.
# Only "CV BACKUP VERIFIED" means the backup can be used.
#
# To restore (into an EMPTY storage folder):
#   gpg --decrypt <file>.tar.gpg | python -m scripts.cv_backup restore --into <folder>
set -euo pipefail
export MSYS_NO_PATHCONV=1
APP=careeros-demo
[ $# -eq 1 ] && [ -d "$1" ] || { echo "usage: backup-cv-files.sh <existing output folder>"; exit 2; }
ROOT=$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })
OUT=$(cd "$1" && { pwd -W 2>/dev/null || pwd; })
case "$OUT/" in "$ROOT"/*) echo "refused: the output folder is inside the repository"; exit 2 ;; esac
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
NAME=cvs-$(date -u +%Y%m%dT%H%M%SZ); FILE="$OUT/$NAME.tar.gpg"; PASS=""; AGAIN=""; DONE=""
cleanup() {
  unset PASS AGAIN
  if [ -z "$DONE" ]; then
    [ ! -e "$FILE" ] || mv "$FILE" "$FILE.unverified"
    echo "CV BACKUP FAILED"
  fi
}
trap cleanup EXIT
crypt() { gpg --batch --quiet --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 "$@" 3< <(printf '%s' "$PASS"); }
source_archive() {
  if [ -n "${CV_BACKUP_TEST_DIR:-}" ]; then # a folder holding storage/, with DATABASE_URL set
    (cd "$CV_BACKUP_TEST_DIR" && PYTHONPATH="$ROOT/backend" CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=test "$PY" -m scripts.cv_backup export --base64)
  else
    fly ssh console -a "$APP" -C "python -m scripts.cv_backup export --base64" </dev/null
  fi
}

IFS= read -rsp "Backup passphrase (16 characters or more): " PASS; echo
IFS= read -rsp "Type it again: " AGAIN; echo
[ "$PASS" = "$AGAIN" ] || { echo "the passphrases differ"; exit 2; }
[ ${#PASS} -ge 16 ] || { echo "the passphrase is too short"; exit 2; }

if [ -n "${CV_BACKUP_TEST_DIR:-}" ]; then
  echo "TEST SOURCE: this is not a production backup"
else
  curl -fsS -m 60 "https://$APP.fly.dev/health" >/dev/null # wakes the machine
fi
echo "1/3 copy, encrypted as it arrives"
source_archive | tr -d '\r' | base64 -d | crypt --symmetric --cipher-algo AES256 --output "$FILE"
echo "2/3 checksum of the encrypted file"
(cd "$OUT" && sha256sum "$NAME.tar.gpg" > "$NAME.tar.gpg.sha256" && sha256sum -c "$NAME.tar.gpg.sha256")
echo "3/3 decrypt in memory and compare every file"
crypt --decrypt "$FILE" | (cd "$ROOT/backend" && "$PY" -m scripts.cv_backup verify)
DONE=1
echo "CV BACKUP VERIFIED: $NAME.tar.gpg (UTC time in the name)"
