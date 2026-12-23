#!/usr/bin/env bash
# Create the restricted database role and stage it as the application's
# DATABASE_URL (docs/security/database-security.md). NEEDS THE OWNER'S
# APPROVAL: it changes the production database's roles and privileges.
#   bash deploy/create-app-role.sh [--new-password]
#
# Nothing restarts: the new secret is only staged. No connection string or
# password is printed or written to a file.
set -euo pipefail
export MSYS_NO_PATHCONV=1 PGCONNECT_TIMEOUT=30
APP=careeros-demo
ROOT=$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
curl -fsS -m 60 "https://$APP.fly.dev/health" >/dev/null # wakes the machine
secret() { fly ssh console -a "$APP" -C "printenv $1" 2>/dev/null | tr -d '\r' | grep -E '^postgres' | sed -E 's/[[:space:]]+$//'; }
OWNER=$(secret ALEMBIC_DATABASE_URL); CURRENT=$(secret DATABASE_URL)
[ -n "$OWNER" ] && [ -n "$CURRENT" ] || { echo "could not read the current connections"; exit 1; }
LINE=$(cd "$ROOT/backend" && CAREEROS_IGNORE_ENV_FILE=1 APP_ENV=development JWT_SECRET_KEY=not-used-by-this-command-0000000000000000 \
  ALEMBIC_DATABASE_URL="$OWNER" DATABASE_URL="$CURRENT" "$PY" -m scripts.database_role create "$@" | tr -d '\r')
printf '%s\n' "$LINE" | fly secrets import --stage --app "$APP"
unset OWNER CURRENT LINE
echo "STAGED. Nothing has restarted. Next: fly secrets deploy --app $APP (with approval)"
