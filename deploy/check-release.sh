#!/usr/bin/env bash
# After a release: Fly's own health check and image; release_checks.py inside
# the machine; then the smoke check and release_checks.py from this computer,
# as a visitor. The demo candidate's password is read into memory for that and
# never printed or written. Changes no setting and stores no file.
#   bash deploy/check-release.sh [digest Fly must report; default: v1.0]
set -euo pipefail
export MSYS_NO_PATHCONV=1
APP=careeros-demo; SITE=https://fextechcareeros.com
DIGEST=${1:-sha256:51b20166682c85e08a8fbe7dade4ebad024934e86e6a5a93fe0fbe6f35ae065c}
HERE=$(cd "$(dirname "$0")" && pwd)
curl -fsS -m 60 "$SITE/health" >/dev/null # wakes the machine
for _ in $(seq 12); do
  SEEN=$(fly machine list --app "$APP" --json | python -c "
import sys, json
m = json.load(sys.stdin)
print(len(m), m[0]['state'], 'cordoned' if m[0].get('cordoned') else 'open', m[0]['config']['guest']['memory_mb'], m[0]['image_ref']['digest'], ','.join(c['status'] for c in m[0].get('checks') or []))" | tr -d '\r')
  [ "$SEEN" != "1 started open 512 $DIGEST passing" ] || break
  sleep 5
done
echo "$SEEN"
[ "$SEEN" = "1 started open 512 $DIGEST passing" ] || { echo "NOT AS EXPECTED: one machine, started, open, 512 MB, the approved image, health check passing"; exit 1; }
CODE=$(base64 -w0 < "$HERE/release_checks.py")
OUT=$(fly ssh console --app "$APP" -C "python -c \"import sys,base64;sys.argv=['release_checks','inside'];exec(base64.b64decode('$CODE'))\"") || true
echo "$OUT"
case "$OUT" in *"inside: all passed"*) ;; *) echo "NOT CONFIRMED"; exit 1 ;; esac
ROOT=$(cd "$HERE/.." && { pwd -W 2>/dev/null || pwd; })
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
DEMO_PASSWORD=$(fly ssh console --app "$APP" -C "printenv DEMO_PASSWORD" 2>/dev/null | tr -d '\r' | grep -v '^Connecting' | tail -1)
[ -n "$DEMO_PASSWORD" ] || { echo "could not read the demo account"; exit 1; }
export DEMO_PASSWORD CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=test
trap 'unset DEMO_PASSWORD' EXIT
cd "$ROOT/backend"
"$PY" -m scripts.smoke_check "$SITE" || { echo "NOT CONFIRMED"; exit 1; }
"$PY" "$ROOT/deploy/release_checks.py" outside "$SITE" || { echo "NOT CONFIRMED"; exit 1; }
echo "RELEASE CHECKS PASSED"
