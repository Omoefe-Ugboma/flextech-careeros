#!/bin/sh
# Give the unprivileged app user the CV storage volume (mounted owned by
# root on Fly.io), then run the command as that user, never as root.
set -e

as_app() {
    if [ "$(id -u)" = "0" ]; then
        setpriv --reuid=careeros --regid=careeros --init-groups "$@"
    else
        "$@"
    fi
}

if [ "$(id -u)" = "0" ]; then
    mkdir -p /app/backend/storage/cvs
    chown -R careeros:careeros /app/backend/storage
    # setpriv changes the user but not HOME, which stays /root (mode 700).
    # libpq looks for optional client certificates under $HOME/.postgresql
    # and fails on "Permission denied" (only "not found" is ignored), so
    # every TLS database connection broke. Give the app user its own home.
    HOME="$(getent passwd careeros | cut -d: -f6)"
    export HOME
fi

# The web application never needs the database owner's connection (only the
# release step and the operator scripts do), so it does not get it.
if [ "$1" = "uvicorn" ]; then
    unset ALEMBIC_DATABASE_URL
fi

# Demo deployments only: create the synthetic demo data if missing. The
# seed is idempotent and needs DEMO_PASSWORD; a failure never blocks start.
if [ "${DEMO_SEED:-false}" = "true" ] && [ "$1" = "uvicorn" ]; then
    as_app python -m scripts.seed_demo --synthetic-data-only || echo "demo seed skipped"
fi

if [ "$(id -u)" = "0" ]; then
    exec setpriv --reuid=careeros --regid=careeros --init-groups "$@"
fi
exec "$@"
