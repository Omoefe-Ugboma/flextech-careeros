"""
PostgreSQL test clean-up: rebuild schema ``public`` with the migrations.

Phase 3.8 makes the audit tables refuse TRUNCATE, so the PostgreSQL
tests can no longer empty the database with ``TRUNCATE ... CASCADE``.
Instead, before each test, schema ``public`` is dropped and rebuilt by
the real Alembic migrations. Dropping a schema is DDL: it fires no row
or TRUNCATE trigger, so no audit protection is relaxed for tests.

Dropping ``public`` must not take anything else with it, so the
clean-up is fail-closed. Before any destructive statement it reads the
catalogues and refuses to continue if:

* an extension is installed in ``public`` (the drop would remove it),
  or a required extension is missing;
* default privileges are tied to ``public`` (the drop would lose them);
* a schema exists outside the allow-list;
* an object outside ``public`` depends on an object in it.

After every rebuild it verifies that the prerequisites still match the
baseline recorded before the first rebuild of the test session.

The module is split so the refusals can be tested without a database:
``read_inventory`` only reads the catalogues, ``check_prerequisites``
and ``baseline_differences`` are pure, and ``rebuild_public`` issues
its first destructive statement only after the checks have passed.
Messages name catalogue metadata only, never row data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from sqlalchemy import text


REQUIRED_EXTENSIONS = frozenset({"plpgsql", "vector"})
# "extensions" holds the pgvector extension (migration c4e7a1b9d2f5),
# outside public so the per-test drop of public never touches it.
ALLOWED_SCHEMAS = frozenset({"public", "pg_catalog", "information_schema", "pg_toast", "extensions"})
EXTENSION_SCHEMA = "extensions"

# Additive, idempotent preparation run on the verified test database
# before its baseline is read: the schema and extension the migrations
# expect. Nothing is dropped or changed if they already exist.
PREPARE_STATEMENTS = (
    f"CREATE SCHEMA IF NOT EXISTS {EXTENSION_SCHEMA}",
    f"CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA {EXTENSION_SCHEMA}",
)
TEMPORARY_SCHEMA = re.compile(r"^pg_(toast_)?temp_[0-9]+$")
LOCK_TIMEOUT = "10s"

# Read-only catalogue queries: the only statements issued before every
# check has passed (AC-42).
QUERIES = {
    "database": "SELECT current_database()",
    "extensions": (
        "SELECT e.extname, e.extversion, n.nspname "
        "FROM pg_extension AS e JOIN pg_namespace AS n ON n.oid = e.extnamespace "
        "ORDER BY 1"
    ),
    "public_schema": (
        "SELECT pg_get_userbyid(n.nspowner), n.nspacl::text "
        "FROM pg_namespace AS n WHERE n.nspname = 'public'"
    ),
    "public_acl": (
        "SELECT CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END, "
        "a.privilege_type, a.is_grantable "
        "FROM pg_namespace AS n, aclexplode(n.nspacl) AS a "
        "WHERE n.nspname = 'public' ORDER BY 1, 2"
    ),
    "settings": (
        "SELECT coalesce(pg_get_userbyid(s.setrole), '(all roles)'), s.setconfig::text "
        "FROM pg_db_role_setting AS s "
        "WHERE s.setdatabase IN (0, (SELECT oid FROM pg_database WHERE datname = current_database())) "
        "ORDER BY 1, 2"
    ),
    "default_privileges": (
        "SELECT pg_get_userbyid(d.defaclrole), "
        "CASE WHEN d.defaclnamespace = 0 THEN NULL ELSE d.defaclnamespace::regnamespace::text END, "
        "d.defaclobjtype::text, d.defaclacl::text "
        "FROM pg_default_acl AS d ORDER BY 1, 2, 3"
    ),
    "schemas": "SELECT n.nspname FROM pg_namespace AS n ORDER BY 1",
    "external_dependencies": """
        WITH deps AS (
          SELECT d.classid, d.objid, d.objsubid, d.deptype,
                 (pg_identify_object(d.classid, d.objid, d.objsubid)).*,
                 CASE d.classid
                   WHEN 'pg_trigger'::regclass    THEN (SELECT t.tgrelid  FROM pg_trigger t    WHERE t.oid = d.objid)
                   WHEN 'pg_rewrite'::regclass    THEN (SELECT r.ev_class FROM pg_rewrite r    WHERE r.oid = d.objid)
                   WHEN 'pg_attrdef'::regclass    THEN (SELECT a.adrelid  FROM pg_attrdef a    WHERE a.oid = d.objid)
                   WHEN 'pg_policy'::regclass     THEN (SELECT p.polrelid FROM pg_policy p     WHERE p.oid = d.objid)
                   WHEN 'pg_constraint'::regclass THEN (SELECT c.conrelid FROM pg_constraint c WHERE c.oid = d.objid)
                 END AS owner_rel
          FROM pg_depend d
          WHERE d.deptype IN ('n', 'a')
            AND (pg_identify_object(d.refclassid, d.refobjid, 0)).schema = 'public')
        SELECT type, identity, deptype::text FROM deps
        WHERE schema IS DISTINCT FROM 'public'
          AND NOT EXISTS (SELECT 1 FROM pg_class c WHERE c.oid = deps.owner_rel
                          AND c.relnamespace = 'public'::regnamespace)
        ORDER BY 1, 2""",
    "vector": (
        "SELECT default_version, installed_version FROM pg_available_extensions "
        "WHERE name = 'vector'"
    ),
}
CATALOGUE_STATEMENTS = frozenset(QUERIES.values())

# Phase 3.8 guard objects that every rebuild at head must contain.
GUARD_FUNCTIONS = frozenset({
    "guard_job_application_approvals",
    "guard_job_application_events",
    "refuse_audit_truncate",
    "refuse_audit_change",  # Phase 4: audit_events
})
GUARD_TRIGGERS = frozenset({
    ("guard_job_application_approvals", "job_application_approvals"),
    ("guard_job_application_events", "job_application_events"),
    ("guard_truncate_job_application_approvals", "job_application_approvals"),
    ("guard_truncate_job_application_events", "job_application_events"),
    ("guard_audit_events", "audit_events"),
    ("guard_truncate_audit_events", "audit_events"),
})

# Read after the rebuild only.
VERIFY_QUERIES = {
    "guard_functions": (
        "SELECT p.proname FROM pg_proc AS p "
        "WHERE p.pronamespace = 'public'::regnamespace "
        "AND p.proname IN ('guard_job_application_approvals', 'guard_job_application_events', "
        "'refuse_audit_truncate', 'refuse_audit_change') ORDER BY 1"
    ),
    "guard_triggers": (
        "SELECT t.tgname, c.relname FROM pg_trigger AS t JOIN pg_class AS c ON c.oid = t.tgrelid "
        "WHERE c.relnamespace = 'public'::regnamespace AND NOT t.tgisinternal "
        "AND t.tgenabled <> 'D' ORDER BY 1"
    ),
}


class CleanupRefused(RuntimeError):
    """The clean-up stopped before dropping anything."""


class CleanupVerificationFailed(RuntimeError):
    """A rebuild finished but the prerequisites no longer match the baseline."""


@dataclass(frozen=True)
class Inventory:
    database: str
    extensions: tuple[tuple[str, str, str], ...]          # (name, version, schema)
    public_owner: str | None
    public_acl: str | None                                # aclitem[] as text; None = default
    public_acl_entries: tuple[tuple[str, str, bool], ...]  # (grantee, privilege, grantable)
    settings: tuple[tuple[str, str], ...]
    default_privileges: tuple[tuple[str, str | None, str, str], ...]  # (role, schema, type, acl)
    schemas: tuple[str, ...]
    external_dependencies: tuple[tuple[str, str, str], ...]  # (type, identity, deptype)
    vector: tuple[str | None, str | None] | None              # (default, installed)


def read_inventory(connection) -> Inventory:
    """Read the catalogues. Issues only the SELECT statements in QUERIES."""

    def rows(name):
        return [tuple(row) for row in connection.execute(text(QUERIES[name])).all()]

    database = rows("database")[0][0]
    public = rows("public_schema")
    vector = rows("vector")
    return Inventory(
        database=database,
        extensions=tuple(rows("extensions")),
        public_owner=public[0][0] if public else None,
        public_acl=public[0][1] if public else None,
        public_acl_entries=tuple(rows("public_acl")),
        settings=tuple(rows("settings")),
        default_privileges=tuple(rows("default_privileges")),
        schemas=tuple(row[0] for row in rows("schemas")),
        external_dependencies=tuple(rows("external_dependencies")),
        vector=vector[0] if vector else None,
    )


def check_prerequisites(inventory: Inventory) -> list[str]:
    """Return every reason not to drop ``public``; an empty list means it is safe."""

    refusals = []
    for name, _version, schema in inventory.extensions:
        if schema == "public":
            refusals.append(f"extension {name!r} is installed in schema public and would be dropped with it")
    installed = {name for name, _version, _schema in inventory.extensions}
    for name in sorted(REQUIRED_EXTENSIONS - installed):
        refusals.append(f"required extension {name!r} is not installed")
    for role, schema, object_type, _acl in inventory.default_privileges:
        if schema == "public":
            refusals.append(
                f"default privileges of role {role!r} for object type {object_type!r} "
                "are tied to schema public and would be lost"
            )
    for schema in inventory.schemas:
        if schema not in ALLOWED_SCHEMAS and not TEMPORARY_SCHEMA.match(schema):
            refusals.append(f"unexpected schema {schema!r} exists")
    for object_type, identity, deptype in inventory.external_dependencies:
        refusals.append(
            f"{object_type} {identity!r} outside schema public depends on it (dependency type {deptype!r})"
        )
    return refusals


def baseline_differences(baseline: Inventory, current: Inventory) -> list[str]:
    """Compare the prerequisites that a rebuild must preserve."""

    differences = []
    for label, attribute in (
        ("database", "database"),
        ("installed extensions", "extensions"),
        ("owner of schema public", "public_owner"),
        ("privileges of schema public", "public_acl"),
        ("database and role settings", "settings"),
        ("default privileges", "default_privileges"),
        ("pgvector availability", "vector"),
    ):
        if getattr(baseline, attribute) != getattr(current, attribute):
            differences.append(f"{label} changed")
    return differences


def quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def restore_statements(baseline: Inventory) -> list[str]:
    """Statements that give the new ``public`` the baseline owner and privileges."""

    statements = [f"ALTER SCHEMA public OWNER TO {quote_identifier(baseline.public_owner)}"]
    if baseline.public_acl is not None:
        statements.append("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        for grantee, privilege, grantable in baseline.public_acl_entries:
            if privilege not in ("USAGE", "CREATE"):
                raise CleanupRefused(f"unexpected privilege {privilege!r} on schema public")
            target = "PUBLIC" if grantee == "PUBLIC" else quote_identifier(grantee)
            option = " WITH GRANT OPTION" if grantable else ""
            statements.append(f"GRANT {privilege} ON SCHEMA public TO {target}{option}")
    return statements


def rebuild_public(
    connection,
    *,
    expected_database: str,
    baseline: Inventory,
    upgrade: Callable[[object], None],
    head: str,
) -> Inventory:
    """
    Drop and rebuild schema ``public`` inside the caller's transaction.

    Runs the identity and prerequisite checks first; refuses (and drops
    nothing) if any fails. Then drops and recreates ``public``, restores
    its baseline owner and privileges, runs ``upgrade(connection)`` and
    verifies the result, including the Phase 3.8 guard functions and
    enabled guard triggers. Returns the inventory after the rebuild.
    """

    inventory = read_inventory(connection)
    if inventory.database != expected_database:
        raise CleanupRefused(f"connected to {inventory.database!r}, expected {expected_database!r}")
    refusals = check_prerequisites(inventory)
    if refusals:
        raise CleanupRefused("clean-up refused before dropping anything: " + "; ".join(refusals))

    connection.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
    connection.execute(text("DROP SCHEMA public CASCADE"))
    connection.execute(text("CREATE SCHEMA public"))
    for statement in restore_statements(baseline):
        connection.execute(text(statement))
    upgrade(connection)

    after = read_inventory(connection)
    problems = baseline_differences(baseline, after)
    problems += [f"after rebuild: {reason}" for reason in check_prerequisites(after)]
    connection.execute(text("DO $$ BEGIN PERFORM 1; END $$"))  # plpgsql runs
    revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    if revision != head:
        problems.append(f"revision is {revision!r}, expected head {head!r}")
    functions = {row[0] for row in connection.execute(text(VERIFY_QUERIES["guard_functions"])).all()}
    if functions != GUARD_FUNCTIONS:
        problems.append(f"guard functions missing: {sorted(GUARD_FUNCTIONS - functions)}")
    triggers = {tuple(row) for row in connection.execute(text(VERIFY_QUERIES["guard_triggers"])).all()}
    if not GUARD_TRIGGERS <= triggers:
        problems.append(f"enabled guard triggers missing: {sorted(GUARD_TRIGGERS - triggers)}")
    if problems:
        raise CleanupVerificationFailed("; ".join(problems))
    return after
