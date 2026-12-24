#!/usr/bin/env bash
# Is production still exactly what a verified backup holds? Read-only.
#   bash deploy/compare-production.sh <manifest of the backup> [columns fingerprint] [--drill | --block-writes | --release]
# The columns fingerprint is printed by check-backup-copy.sh.
#
# THE THREE OPTIONS CHANGE PRODUCTION AND NEED THE OWNER'S APPROVAL.
# All take the site offline: traffic off (cordon), then the only machine
# stopped. Everything in CareerOS that writes (requests, both background
# workers, the start-up seed) is that one process. Being offline is checked
# from outside, with real requests, which must fail and must not start it.
#   --drill         puts it straight back online and proves that it works.
#                   Nothing is compared or deployed.
#   --block-writes  also requires that nothing writes for 20 seconds, during
#                   the comparison and 11 seconds after it. On a match the
#                   site STAYS offline. Otherwise it is put back.
#   --release       the same, then at once the deployment with its migrations.
#                   `fly deploy` leaves a stopped machine stopped, so before
#                   the new version starts, everything in the backup must
#                   still be there unchanged: a write between the comparison
#                   and the migrations would show. Only then: online.
# The connection string is never printed or written.
set -euo pipefail
export MSYS_NO_PATHCONV=1 PGCONNECT_TIMEOUT=30
APP=careeros-demo; MACHINE=d8d97e70f256d8; SITES="https://fextechcareeros.com https://$APP.fly.dev"
NEW_IMAGE=registry.fly.io/$APP:rel-a1ad5e0
NEW_DIGEST=sha256:51b20166682c85e08a8fbe7dade4ebad024934e86e6a5a93fe0fbe6f35ae065c
NEW_REVISION=c6e2f8a4d1b9
OLD_DIGEST=sha256:96d2e0fed2684c34e35c294e2d00d4007d8c28ea55d8f60d4f08d45494dabdf1
[ $# -ge 1 ] && [ -f "$1" ] || { echo "usage: compare-production.sh <manifest> [columns fingerprint] [--drill | --block-writes | --release]"; exit 2; }
MANIFEST=$(cd "$(dirname "$1")" && { pwd -W 2>/dev/null || pwd; })/$(basename "$1"); shift
COLUMNS_ARE=(); MODE=""
for a in "$@"; do case "$a" in --drill | --block-writes | --release) MODE=${a#--} ;; --*) echo "unknown option $a"; exit 2 ;; *) COLUMNS_ARE=(--columns "$a") ;; esac; done
ROOT=$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
CONFIG="$ROOT/../careeros-release-a1ad5e0/fly.toml"
[ "$MODE" != release ] || { [ -f "$CONFIG" ] && [ ${#COLUMNS_ARE[@]} -gt 0 ]; } || { echo "--release needs the columns fingerprint and $CONFIG"; exit 2; }
# "stopped cordoned sha256:..."; anything but our one machine is an error.
machine() { fly machine list --app "$APP" --json | "$PY" -c "
import sys, json
m = [x for x in json.load(sys.stdin) if x['config'].get('metadata', {}).get('fly_process_group') != 'fly_app_release_command']
print(m[0]['state'], 'cordoned' if m[0].get('cordoned') else 'open', m[0]['image_ref']['digest']) if [x['id'] for x in m] == ['$MACHINE'] else print('unexpected machines')" | tr -d '\r'; }
offline() { case "$(machine)" in "stopped cordoned "*) ;; *) return 1 ;; esac; }
# After the deployment: v1.0 must not run before the last comparison.
still_off() {
  offline || { fly machine cordon "$MACHINE" --app "$APP" || true; }
  offline && return 0
  echo "THE NEW VERSION STARTED TOO EARLY: $(machine). Stopping it"
  fly machine cordon "$MACHINE" --app "$APP" || true
  fly machine stop "$MACHINE" --app "$APP" --wait-timeout 60s || true
  echo "now $(machine)"; return 1
}
healthy() { for s in $SITES; do curl -fsS -m 20 "$s/health/ready" >/dev/null 2>&1 || return 1; done; }
online() {
  echo "putting the site online"
  fly machine uncordon "$MACHINE" --app "$APP" || true
  fly machine start "$MACHINE" --app "$APP" || true
  for _ in $(seq 18); do healthy && { OFFLINE=""; echo "THE SITE IS ONLINE: both addresses answer, database ready"; return 0; }; sleep 5; done
  echo "THE SITE DID NOT COME ONLINE${KEEP:+ on the new version}"; [ -n "$KEEP" ] || echo "see 'Site does not come back' in the release-day checklist"; return 1
}
compare() {
  date -u +"compared at %Y-%m-%dT%H:%M:%SZ"
  (cd "$ROOT/backend" && PRODUCTION_DB_URL=$URL CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=test "$PY" "$ROOT/deploy/compare_with_backup.py" \
    --url-env PRODUCTION_DB_URL --manifest "$MANIFEST" "$@")
}
URL=""; OFFLINE=""; OK=""; KEEP=""
finish() {
  unset URL
  [ -z "$OFFLINE" ] || [ -n "$OK$KEEP" ] || online || true
  [ -n "$OK" ] || echo "NOT CONFIRMED: ${KEEP:-do not deploy}"
}
trap finish EXIT
curl -fsS -m 60 "https://$APP.fly.dev/health" >/dev/null # wakes the machine
URL=$(fly ssh console -a "$APP" -C "printenv ALEMBIC_DATABASE_URL" 2>/dev/null | tr -d '\r' | grep -E '^postgres' | sed -E 's/[[:space:]]+$//')
[ -n "$URL" ] || { echo "could not read the connection"; exit 1; }
QUIET=()
if [ -n "$MODE" ]; then
  healthy || { echo "the site is not healthy to begin with"; exit 1; }
  [ "$(machine)" = "started open $OLD_DIGEST" ] || { echo "production is not the one v21 machine: $(machine)"; exit 1; }
  OFFLINE=1
  fly machine cordon "$MACHINE" --app "$APP"
  fly machine stop "$MACHINE" --app "$APP" --wait-timeout 60s
  # Fly lifts the traffic block after its own automatic stops: set it again.
  offline || fly machine cordon "$MACHINE" --app "$APP" || true
  offline || { echo "NOT OFFLINE: the machine is $(machine)"; exit 1; }
  for s in $SITES; do ! curl -fsS -m 15 "$s/health" >/dev/null 2>&1 || { echo "TRAFFIC IS NOT BLOCKED: $s still answers"; exit 1; }; done
  sleep 5; offline || { echo "TRAFFIC IS NOT BLOCKED: a request started the machine"; exit 1; }
  echo "SITE OFFLINE: both addresses refuse requests, and requests do not start the machine"
  if [ "$MODE" = drill ]; then online || exit 1; OK=1; echo "DRILL PASSED"; exit 0; fi
  QUIET=(--require-quiet 20)
fi
compare "${COLUMNS_ARE[@]}" "${QUIET[@]}" || exit 1
[ -z "$MODE" ] || offline || { echo "the machine did not stay offline during the comparison"; exit 1; }
echo "PRODUCTION MATCHES THE BACKUP: $(basename "$MANIFEST" .manifest.json)"
if [ "$MODE" = block-writes ]; then echo "The site is still offline. To put it back: fly machine uncordon $MACHINE --app $APP; fly machine start $MACHINE --app $APP"; fi
if [ "$MODE" = release ]; then
  date -u +"deploying at %Y-%m-%dT%H:%M:%SZ"
  if ! fly deploy --config "$CONFIG" --app "$APP" --ha=false --image "$NEW_IMAGE"; then
    echo "THE DEPLOYMENT FAILED"
    KEEP="the site stays OFFLINE. The database or the version may have changed: roll back with section 4 of the release package"
    # Refused before anything changed? Then v21 goes back online.
    case "$(machine)" in *" $OLD_DIGEST") if compare "${COLUMNS_ARE[@]}"; then KEEP=""; echo "nothing was changed"; fi ;; esac
    exit 1
  fi
  KEEP="the site stays OFFLINE after the migrations. Decide: roll back with section 4 of the release package, or go on"
  case "$(machine)" in *" $NEW_DIGEST") ;; *) echo "not the approved image: $(machine)"; exit 1 ;; esac
  still_off || exit 1
  compare --migrated "$NEW_REVISION" || { echo "SOMETHING WAS WRITTEN between the comparison and the start"; exit 1; }
  still_off || exit 1
  online || { KEEP="roll back with section 4 of the release package"; exit 1; }
  echo "DEPLOYED: now the checks in section 5 of the release-day checklist"
fi
OK=1
