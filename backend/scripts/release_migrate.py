"""Fly.io release step: migrate the production database only when approved.

    python -m scripts.release_migrate

Fly runs this on a temporary machine before every release; a non-zero
exit aborts the release and the running version stays in place.

* Database already at the head revision: nothing to do, exit 0.
* Database behind: migrate only if MIGRATION_APPROVED_REVISION names
  exactly the head revision this image would migrate to. Setting that
  secret is the project owner's explicit approval, given after the
  backup and checks in docs/deployment/release-runbook.md.
* After a migration, the restricted application role's privileges are
  applied again if that role exists, so new audit tables are protected.
* Anything else (no approval, approval for another revision, a database
  ahead of this image, more than one head): exit 1, nothing changed.

Migrations need the owner role on a direct (unpooled) connection:
ALEMBIC_DATABASE_URL must be set and must not be a Neon "-pooler" host,
because migrations take table locks and set lock timeouts that a
transaction pooler does not keep. Connection details are never printed.
"""

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, make_url
from sqlalchemy.pool import NullPool

from app.core.config import settings
from scripts import database_role

BACKEND_DIR = Path(__file__).resolve().parents[1]
APPROVAL_VARIABLE = "MIGRATION_APPROVED_REVISION"


class ReleaseRefused(Exception):
    pass


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def head_revision(config: Config) -> str:
    heads = ScriptDirectory.from_config(config).get_heads()
    if len(heads) != 1:
        raise ReleaseRefused(f"expected one migration head, found {len(heads)}")
    return heads[0]


def migration_url() -> str:
    url = settings.ALEMBIC_DATABASE_URL
    if not url:
        raise ReleaseRefused("ALEMBIC_DATABASE_URL is not set (the owner role's direct connection)")
    if "-pooler" in (make_url(url).host or ""):
        raise ReleaseRefused("ALEMBIC_DATABASE_URL is a pooled (-pooler) host; migrations need the direct host")
    return url


def current_revision(url: str) -> str | None:
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    finally:
        engine.dispose()


def decide(current: str | None, head: str, approved: str | None, known: set[str]) -> str:
    """Return "up_to_date" or "migrate", or raise ReleaseRefused."""
    if current == head:
        return "up_to_date"
    if current is not None and current not in known:
        raise ReleaseRefused(f"database revision {current} is unknown to this image (newer code deployed before?)")
    if not approved:
        raise ReleaseRefused(
            f"database is at {current or 'an empty schema'}, this image needs {head}: "
            f"set {APPROVAL_VARIABLE}={head} after the backup and checks in the release runbook"
        )
    if approved.strip() != head:
        raise ReleaseRefused(f"{APPROVAL_VARIABLE} is {approved.strip()}, but this image migrates to {head}")
    return "migrate"


def restrict_application_role(url: str) -> bool:
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
    try:
        used = database_role.reapply_after_migration(engine, database_role.ROLE)
    except Exception as error:
        # The migration is committed; the running version keeps serving.
        print(f"application role privileges could not be applied: {type(error).__name__}")
        return False
    finally:
        engine.dispose()
    print("application role privileges applied" if used else "application role not in use: privileges unchanged")
    return True


def main() -> int:
    config = alembic_config()
    try:
        head = head_revision(config)
        url = migration_url()
        current = current_revision(url)
        known = {script.revision for script in ScriptDirectory.from_config(config).walk_revisions()}
        decision = decide(current, head, os.environ.get(APPROVAL_VARIABLE), known)
    except ReleaseRefused as refusal:
        print(f"release refused: {refusal}")
        return 1

    if decision == "up_to_date":
        print(f"database already at {head}: no migration")
        return 0

    print(f"approved migration: {current or 'empty schema'} -> {head}")
    command.upgrade(config, head)
    after = current_revision(url)
    if after != head:
        print(f"migration finished at {after}, expected {head}")
        return 1
    print(f"database now at {head}")
    if not restrict_application_role(url):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
