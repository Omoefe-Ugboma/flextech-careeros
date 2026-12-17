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
