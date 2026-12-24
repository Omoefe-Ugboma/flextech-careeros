#!/usr/bin/env bash
# After a release: Fly's own health check and image, then release_checks.py
# inside the running machine (it has the demo password; nothing is copied out).
# Changes no setting and stores no file; it signs in once as the demo candidate.
set -euo pipefail
export MSYS_NO_PATHCONV=1
APP=careeros-demo; SITE=https://fextechcareeros.com
DIGEST=sha256:51b20166682c85e08a8fbe7dade4ebad024934e86e6a5a93fe0fbe6f35ae065c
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
OUT=$(fly ssh console --app "$APP" -C "python -c \"import sys,base64;sys.argv=['release_checks','$SITE'];exec(base64.b64decode('$CODE'))\"") || true
echo "$OUT"
case "$OUT" in *"RELEASE CHECKS PASSED"*) ;; *) echo "NOT CONFIRMED"; exit 1 ;; esac
