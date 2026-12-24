#!/usr/bin/env bash
# Is production still exactly what a verified backup holds? Read-only.
#   bash deploy/compare-production.sh <manifest of the backup> [columns fingerprint] [--block-writes | --drill]
# The columns fingerprint is printed by check-backup-copy.sh.
#
# --block-writes and --drill CHANGE PRODUCTION AND NEED THE OWNER'S APPROVAL.
# Both take the site offline: traffic off (cordon), then the only machine
# stopped. Everything that writes (requests, both background workers, the
# start-up seed) is that one process. Being offline is then checked from
# outside, with real requests, which must fail and must not start it.
#   --drill         puts it straight back online and proves that it works.
#                   Nothing is compared or deployed.
#   --block-writes  also requires that no transaction writes for 20 seconds
#                   and during the comparison. On a match the site STAYS
#                   offline for the deployment. Otherwise it is put back.
# The connection string is never printed or written.
set -euo pipefail
export MSYS_NO_PATHCONV=1 PGCONNECT_TIMEOUT=30
APP=careeros-demo; MACHINE=d8d97e70f256d8; SITES="https://fextechcareeros.com https://$APP.fly.dev"
[ $# -ge 1 ] && [ -f "$1" ] || { echo "usage: compare-production.sh <manifest> [columns fingerprint] [--block-writes | --drill]"; exit 2; }
MANIFEST=$(cd "$(dirname "$1")" && { pwd -W 2>/dev/null || pwd; })/$(basename "$1"); shift
OPTIONS=(); BLOCK=""; DRILL=""
for a in "$@"; do case "$a" in --block-writes) BLOCK=1 ;; --drill) BLOCK=1; DRILL=1 ;; *) OPTIONS+=(--columns "$a") ;; esac; done
ROOT=$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
state() { fly machine list --app "$APP" --json | "$PY" -c "import sys,json; m=json.load(sys.stdin); print(m[0]['state'] if [x['id'] for x in m]==['$MACHINE'] else 'unexpected machines')" | tr -d '\r'; }
healthy() { for s in $SITES; do curl -fsS -m 20 "$s/health/ready" >/dev/null 2>&1 || return 1; done; }
online() {
  echo "putting the site back online"
  fly machine uncordon "$MACHINE" --app "$APP" || true
  fly machine start "$MACHINE" --app "$APP" || true
  for _ in $(seq 18); do healthy && { OFFLINE=""; echo "THE SITE IS BACK ONLINE: both addresses answer, database ready"; return 0; }; sleep 5; done
  echo "THE SITE DID NOT COME BACK: see 'Site does not come back' in the release-day checklist"; return 1
}
URL=""; OFFLINE=""; OK=""
finish() {
  unset URL
  [ -z "$OFFLINE" ] || [ -n "$OK" ] || online || true
  [ -n "$OK" ] || echo "NOT CONFIRMED: do not deploy"
}
trap finish EXIT
curl -fsS -m 60 "https://$APP.fly.dev/health" >/dev/null # wakes the machine
URL=$(fly ssh console -a "$APP" -C "printenv ALEMBIC_DATABASE_URL" 2>/dev/null | tr -d '\r' | grep -E '^postgres' | sed -E 's/[[:space:]]+$//')
[ -n "$URL" ] || { echo "could not read the connection"; exit 1; }
if [ -n "$BLOCK" ]; then
  healthy || { echo "the site is not healthy to begin with"; exit 1; }
  OFFLINE=1
  fly machine cordon "$MACHINE" --app "$APP"
  fly machine stop "$MACHINE" --app "$APP" --wait-timeout 60s
  [ "$(state)" = stopped ] || { echo "the machine did not stop"; exit 1; }
  for s in $SITES; do ! curl -fsS -m 15 "$s/health" >/dev/null 2>&1 || { echo "TRAFFIC IS NOT BLOCKED: $s still answers"; exit 1; }; done
  sleep 5; [ "$(state)" = stopped ] || { echo "TRAFFIC IS NOT BLOCKED: a request started the machine"; exit 1; }
  echo "SITE OFFLINE: both addresses refuse requests, and requests do not start the machine"
  if [ -n "$DRILL" ]; then online || exit 1; OK=1; echo "DRILL PASSED"; exit 0; fi
  OPTIONS+=(--require-quiet 20)
fi
date -u +"compared at %Y-%m-%dT%H:%M:%SZ"
(cd "$ROOT/backend" && PRODUCTION_DB_URL=$URL CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=test "$PY" "$ROOT/deploy/compare_with_backup.py" \
  --url-env PRODUCTION_DB_URL --manifest "$MANIFEST" "${OPTIONS[@]}") || exit 1
if [ -n "$BLOCK" ]; then [ "$(state)" = stopped ] || { echo "the machine started during the comparison"; exit 1; }; fi
OK=1
echo "PRODUCTION MATCHES THE BACKUP: $(basename "$MANIFEST" .manifest.json)"
[ -z "$BLOCK" ] || echo "The site is still offline. Deploy now, or: fly machine uncordon $MACHINE --app $APP; fly machine start $MACHINE --app $APP"
