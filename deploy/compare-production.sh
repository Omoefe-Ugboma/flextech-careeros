#!/usr/bin/env bash
# Is production still exactly what a verified backup holds? Read-only.
#   bash deploy/compare-production.sh <manifest of the backup> [columns fingerprint] [--block-writes]
# The columns fingerprint is printed by check-backup-copy.sh.
#
# --block-writes CHANGES PRODUCTION AND NEEDS THE OWNER'S APPROVAL: it takes
# the site offline first (traffic off, machine stopped), so that nothing can
# be written between this comparison and the deployment. On a match the site
# STAYS offline for the deployment. On anything else it is put back online.
# The connection string is never printed or written.
set -euo pipefail
export MSYS_NO_PATHCONV=1 PGCONNECT_TIMEOUT=30
APP=careeros-demo; MACHINE=d8d97e70f256d8
[ $# -ge 1 ] && [ -f "$1" ] || { echo "usage: compare-production.sh <manifest> [columns fingerprint] [--block-writes]"; exit 2; }
MANIFEST=$(cd "$(dirname "$1")" && { pwd -W 2>/dev/null || pwd; })/$(basename "$1"); shift
COLUMNS=(); BLOCK=""
for a in "$@"; do case "$a" in --block-writes) BLOCK=1 ;; *) COLUMNS=(--columns "$a") ;; esac; done
ROOT=$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
state() { fly machine list --app "$APP" --json | "$PY" -c "import sys,json; print(next(m['state'] for m in json.load(sys.stdin) if m['id']=='$MACHINE'))" | tr -d '\r'; }
URL=""; OFFLINE=""; MATCH=""
finish() {
  unset URL
  if [ -n "$OFFLINE" ] && [ -z "$MATCH" ]; then
    echo "putting the site back online"; fly machine uncordon "$MACHINE" --app "$APP" || true; fly machine start "$MACHINE" --app "$APP" || true
  fi
  [ -n "$MATCH" ] || echo "NOT CONFIRMED: do not deploy"
}
trap finish EXIT
curl -fsS -m 60 "https://$APP.fly.dev/health" >/dev/null # wakes the machine
URL=$(fly ssh console -a "$APP" -C "printenv ALEMBIC_DATABASE_URL" 2>/dev/null | tr -d '\r' | grep -E '^postgres' | sed -E 's/[[:space:]]+$//')
[ -n "$URL" ] || { echo "could not read the connection"; exit 1; }
if [ -n "$BLOCK" ]; then
  OFFLINE=1
  fly machine cordon "$MACHINE" --app "$APP"
  fly machine stop "$MACHINE" --app "$APP" --wait-timeout 60s
  [ "$(state)" = stopped ] || { echo "the machine did not stop"; exit 1; }
  echo "SITE OFFLINE: no traffic, application stopped"
fi
date -u +"compared at %Y-%m-%dT%H:%M:%SZ"
(cd "$ROOT/backend" && PRODUCTION_DB_URL=$URL CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=test "$PY" "$ROOT/deploy/compare_with_backup.py" \
  --url-env PRODUCTION_DB_URL --manifest "$MANIFEST" "${COLUMNS[@]}") || exit 1
if [ -n "$BLOCK" ]; then [ "$(state)" = stopped ] || { echo "the machine started during the comparison"; exit 1; }; fi
MATCH=1
echo "PRODUCTION MATCHES THE BACKUP: $(basename "$MANIFEST" .manifest.json)"
[ -z "$BLOCK" ] || echo "The site is still offline. Deploy now, or: fly machine uncordon $MACHINE --app $APP; fly machine start $MACHINE --app $APP"
