"""Start a throwaway CareerOS stack for the browser acceptance suite.

    python scripts/e2e_server.py          (Playwright starts it: frontend/playwright.config.ts)

Steps: check the configuration is a test one, drop and re-create the
``*_e2e`` database, migrate it to head, seed the synthetic dataset, then
serve the API and the built frontend from one origin with uvicorn. The
server connects as a restricted role (scripts/database_role.py), as
production should, so a journey that needs more privilege fails here.

Required environment (Playwright's config sets all of it):

    E2E_DATABASE_URL  postgresql+psycopg://.../<name ending in _e2e>
    E2E_PASSWORD      password for every synthetic account (12+ characters)
    E2E_WORKDIR       scratch folder: uploaded CVs and the email sink
    E2E_PORT          port to serve on (default 8765)
    FRONTEND_DIST_DIR the built frontend (npm run build)
    E2E_CONTROLS      "1": switch the real-user controls on (optional)

It never reads backend/.env (CAREEROS_IGNORE_ENV_FILE=1), uses the
deterministic fake AI provider and writes emails to files. It refuses
any database whose name does not end in ``_e2e``, so it can never drop
a development, test-suite or production database.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from scripts import database_role  # noqa: E402

APP_ROLE = "careeros_e2e_app"


def fail(message: str) -> None:
    print(f"e2e_server: {message}", file=sys.stderr)
    sys.exit(2)


def main() -> None:
    url = os.environ.get("E2E_DATABASE_URL", "").strip()
    if not url:
        fail("set E2E_DATABASE_URL.")
    target = make_url(url)
    if target.get_backend_name() != "postgresql" or not (target.database or "").endswith("_e2e"):
        fail("E2E_DATABASE_URL must be PostgreSQL with a database name ending in '_e2e'.")
    host = (target.host or "").lower()
    if any(marker in host for marker in ("neon.tech", "fly.dev", "fextechcareeros")):
        fail("E2E_DATABASE_URL points at a hosted service; use a local or CI container.")
    password = os.environ.get("E2E_PASSWORD", "")
    if len(password) < 12:
        fail("set E2E_PASSWORD (at least 12 characters).")
    workdir = Path(os.environ.get("E2E_WORKDIR", BACKEND.parent / "frontend" / "e2e" / ".run")).resolve()
    port = os.environ.get("E2E_PORT", "8765")
    dist = os.environ.get("FRONTEND_DIST_DIR", "")
    if not dist or not (Path(dist) / "index.html").is_file():
        fail("set FRONTEND_DIST_DIR to a built frontend (run npm run build first).")

    # Fresh database every run: tests never depend on an earlier run.
    name = target.database
    admin = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        connection.execute(text(f'DROP ROLE IF EXISTS "{APP_ROLE}"'))
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    with create_engine(url).connect() as connection:
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS extensions"))
        connection.commit()

    workdir.mkdir(parents=True, exist_ok=True)
    sink = workdir / "emails"
    for old in sink.glob("*.json") if sink.exists() else []:
        old.unlink()

    env = {
        **os.environ,
        "CAREEROS_IGNORE_ENV_FILE": "1",
        "APP_ENV": "test",
        "DATABASE_URL": url,
        "ALEMBIC_DATABASE_URL": url,
        "JWT_SECRET_KEY": os.environ.get("E2E_JWT_SECRET", "e2e-only-signing-key-0000000000000000000000000"),
        "AI_PROVIDER": "fake",
        "DEMO_LOGIN_ENABLED": "true",
        "EMPLOYER_APPLICATIONS_ENABLED": "true",
        "OPENAI_API_KEY": "fake-ai-test-mode",
        # One provider retry per AI call: e2e failure markers ([[fail-ai:N]])
        # count on it (N = 2 fails one whole extraction).
        "OPENAI_MAX_RETRIES": "1",
        # A short retry cooldown so browser tests need not wait a minute.
        "EXTRACTION_RETRY_COOLDOWN_SECONDS": "3",
        "RESEND_API_KEY": "",
        "EMAIL_SINK_DIR": str(sink),
        "FRONTEND_URL": f"http://127.0.0.1:{port}",
        "CORS_ORIGINS": f"http://127.0.0.1:{port}",
        "COOKIE_SECURE": "false",
        "LOG_FORMAT": "text",
        "LOG_LEVEL": "WARNING",
        "PYTHONPATH": str(BACKEND),
        "FRONTEND_DIST_DIR": str(Path(dist).resolve()),
    }
    python = sys.executable
    subprocess.run([python, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)
    subprocess.run([python, "-m", "scripts.seed_e2e"], cwd=workdir, env=env, check=True)
    # The people a visitor can explore the demo as.
    marker = workdir / "storage" / "showcase-seeding"
    marker.unlink(missing_ok=True)  # an interrupted earlier run; its database is gone
    showcase = [python, "-m", "scripts.seed_showcase", "seed", "--synthetic-data-only"]
    subprocess.run(showcase, cwd=workdir, env=env, check=True)

    app_password = database_role.new_password()
    owner = create_engine(url)
    database_role.set_up_role(owner, app_password, role=APP_ROLE)
    owner.dispose()
    restricted = target.set(username=APP_ROLE, password=app_password)
    env["DATABASE_URL"] = restricted.render_as_string(hide_password=False)
    del env["ALEMBIC_DATABASE_URL"]
    with create_engine(restricted).connect() as connection:
        found = database_role.problems(connection)
    if found:
        fail("the application role is not restricted: " + "; ".join(found))
    if os.environ.get("E2E_CONTROLS") == "1":
        # The real-user controls, all on (frontend/e2e/controls). Still a
        # demonstration: DATA_MODE stays "demo".
        env |= {
            "PRIVACY_NOTICE_URL": f"http://127.0.0.1:{port}/privacy-notice-test",
            "PRIVACY_NOTICE_VERSION": "e2e-1",
            "REGISTRATION_MODE": "invited",
            "SECOND_FACTOR_KEY": "e2e-only-second-factor-key-000000000000000",
            "ADMIN_SECOND_FACTOR_REQUIRED": "true",
            "CV_QUEUE_ENABLED": "true",
            "ACCOUNT_PURGE_ENABLED": "true",
        }
        if os.environ.get("E2E_LIVE") == "1":
            # Real-user mode (frontend/e2e/live), allowed here only because
            # APP_ENV is "test".
            env["DATA_MODE"] = "live"
    print(f"e2e_server: serving on http://127.0.0.1:{port}", flush=True)
    server = [python, "-m", "uvicorn", "app.serve:app", "--host", "127.0.0.1", "--port", port, "--log-level", "warning"]
    sys.exit(subprocess.call(server, cwd=workdir, env=env))


if __name__ == "__main__":
    main()
