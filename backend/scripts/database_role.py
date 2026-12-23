"""The application's restricted database role (docs/security/database-security.md).

    python -m scripts.database_role check     read-only: may the role in
                                              DATABASE_URL do only what it should?
    python -m scripts.database_role apply     as the owner (ALEMBIC_DATABASE_URL):
                                              run deploy/neon-app-role.sql again
    python -m scripts.database_role create    as the owner: create the role with a
                                              generated password, restrict it, check
                                              it, and write "DATABASE_URL=..." to a
                                              pipe. Run it with deploy/create-app-role.sh
    ... create --new-password                 the same for an existing role

The role is created with SQL, never in the Neon console: Neon adds roles
made in its console, CLI or API to neon_superuser, which can write to
every table whatever is granted or revoked here.

"check" looks at effective privileges, so inherited ones count. Nothing
secret is printed; "create" refuses to write to a screen.
"""

import argparse
import re
import secrets
import string
import sys
from pathlib import Path

from psycopg import sql
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

SCRIPT_ROLE = "careeros_app"  # the name written in the SQL script
ROLE = SCRIPT_ROLE
ROLE_SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "neon-app-role.sql"
AUDIT_TABLES = ("audit_events", "candidate_access_audit_events", "job_application_approvals", "job_application_events")

GUARDED_TABLES = r"""
SELECT DISTINCT c.relname FROM pg_trigger t
JOIN pg_proc p ON p.oid = t.tgfoid JOIN pg_class c ON c.oid = t.tgrelid
WHERE NOT t.tgisinternal AND c.relnamespace = 'public'::regnamespace
  AND (p.proname LIKE 'guard\_%' OR p.proname IN ('refuse_audit_truncate', 'refuse_audit_change'))
"""


class RoleRefused(Exception):
    """Safe to print: never contains connection details."""


def role_exists(connection, role: str = ROLE) -> bool:
    return connection.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}).scalar() is not None


def apply_privileges(connection, role: str = ROLE) -> None:
    """Run the role script on an owner connection, in its transaction."""
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", role):
        raise RoleRefused("invalid role name")
    script = ROLE_SCRIPT.read_text(encoding="utf-8").replace(SCRIPT_ROLE, role)
    connection.connection.driver_connection.execute(script)


def reapply_after_migration(engine: Engine, role: str = ROLE) -> bool:
    """Cover tables a migration just added. False when the role is not in use."""
    with engine.begin() as connection:
        if not role_exists(connection, role):
            return False
        apply_privileges(connection, role)
    return True


def problems(connection) -> list[str]:
    """What the connected role can do but should not, or cannot do but needs."""
    found: list[str] = []

    def rows(statement: str, **params):
        return connection.execute(text(statement), params).all()

    def yes(statement: str) -> bool:
        return bool(connection.execute(text(statement)).scalar())

    for attribute in ("rolsuper", "rolcreatedb", "rolcreaterole", "rolreplication", "rolbypassrls"):
        if yes(f"SELECT {attribute} FROM pg_roles WHERE rolname = current_user"):
            found.append(f"has the attribute {attribute[3:]}")
    member = "SELECT pg_get_userbyid(roleid) FROM pg_auth_members WHERE member = (SELECT oid FROM pg_roles WHERE rolname = current_user)"
    found += [f"belongs to the role {name}" for (name,) in rows(member)]
    if yes(
        "SELECT EXISTS (SELECT 1 FROM pg_shdepend WHERE deptype = 'o' AND refclassid = 'pg_authid'::regclass "
        "AND refobjid = (SELECT oid FROM pg_roles WHERE rolname = current_user))"
    ):
        found.append("owns database objects")
    if yes("SELECT has_schema_privilege('public', 'CREATE')"):
        found.append("can create objects in schema public")
    for privilege in ("CREATE", "TEMPORARY"):
        if yes(f"SELECT has_database_privilege(current_database(), '{privilege}')"):
            found.append(f"has {privilege} on the database")
    if yes("SELECT has_parameter_privilege('session_replication_role', 'SET')"):
        found.append("can switch off triggers")

    guarded = {name for (name,) in rows(GUARDED_TABLES)}
    found += [f"{name}: the append-only guard is missing" for name in sorted(set(AUDIT_TABLES) - guarded)]
    disabled = (
        "SELECT DISTINCT tgrelid::regclass::text FROM pg_trigger WHERE NOT tgisinternal AND tgenabled NOT IN ('O', 'A')"
    )
    found += [f"{name}: a trigger is switched off" for (name,) in rows(disabled)]

    privileges = """
        SELECT c.relname, p.name,
               has_table_privilege(c.oid, p.name)
               OR (p.name = 'UPDATE' AND has_any_column_privilege(c.oid, 'UPDATE'))
        FROM pg_class c
        CROSS JOIN unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','TRIGGER','REFERENCES']) AS p(name)
        WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p')
        ORDER BY c.relname, p.name
    """
    for table, privilege, held in rows(privileges):
        if table == "alembic_version":
            expected = privilege == "SELECT"
        elif table in guarded or table in AUDIT_TABLES:
            expected = privilege in ("SELECT", "INSERT")
        else:
            expected = privilege in ("SELECT", "INSERT", "UPDATE", "DELETE")
        if held != expected:
            found.append(f"{table}: {'must not have' if held else 'needs'} {privilege}")
    sequences = (
        "SELECT relname FROM pg_class WHERE relkind = 'S' AND relnamespace = 'public'::regnamespace "
        "AND CASE WHEN relkind = 'S' THEN NOT has_sequence_privilege(oid, 'USAGE') END"
    )
    found += [f"{name}: needs USAGE" for (name,) in rows(sequences)]
    return found


def new_password() -> str:
    """URL-safe, and always inside Neon's rules (length, four kinds of
    character, no character three times in a row)."""
    alphabet = string.ascii_letters + string.digits + "-_"
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(40))
        kinds = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "-_")
        if all(set(value) & set(kind) for kind in kinds) and not re.search(r"(.)\1\1", value):
            return value


def set_up_role(owner: Engine, password: str, *, role: str = ROLE, replace_password: bool = False) -> None:
    """Create the role (or change its password) and restrict it, all in
    one transaction."""
    with owner.begin() as connection:
        exists = role_exists(connection, role)
        if exists and not replace_password:
            raise RoleRefused(f"the role {role} already exists; use --new-password to replace its password")
        if replace_password and not exists:
            raise RoleRefused(f"the role {role} does not exist")
        statement = "ALTER ROLE {} PASSWORD {}" if exists else "CREATE ROLE {} LOGIN PASSWORD {}"
        connection.connection.driver_connection.execute(
            sql.SQL(statement).format(sql.Identifier(role), sql.Literal(password))
        )
        apply_privileges(connection, role)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("check", "apply", "create"))
    parser.add_argument(
        "--new-password", action="store_true", help="with create: the role exists, replace its password"
    )
    args = parser.parse_args(argv)

    # Imported here so that other scripts can use the functions above
    # without application settings.
    from app.core.config import settings
    from app.core.database import connect_args_for

    def engine_for(url) -> Engine:
        rendered = url if isinstance(url, str) else url.render_as_string(hide_password=False)
        return create_engine(
            rendered, poolclass=NullPool, hide_parameters=True, connect_args=connect_args_for(rendered)
        )

    def report(engine: Engine) -> bool:
        with engine.connect() as connection:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            found = problems(connection)
        for problem in found:
            print(f"PROBLEM  {problem}", file=sys.stderr)
        print("database role: " + (f"{len(found)} problem(s)" if found else "restricted as designed"), file=sys.stderr)
        return not found

    try:
        if args.action == "check":
            return 0 if report(engine_for(settings.DATABASE_URL)) else 1

        if not settings.ALEMBIC_DATABASE_URL:
            raise RoleRefused("ALEMBIC_DATABASE_URL is not set (the owner role's direct connection)")
        owner = engine_for(settings.ALEMBIC_DATABASE_URL)
        if args.action == "apply":
            if not reapply_after_migration(owner, ROLE):
                raise RoleRefused(f"the role {ROLE} does not exist")
            print("privileges applied", file=sys.stderr)
            return 0

        if sys.stdout.isatty():
            raise RoleRefused(
                "the result contains a password: run deploy/create-app-role.sh, which keeps it off screen"
            )
        password = new_password()
        set_up_role(owner, password, role=ROLE, replace_password=args.new_password)
        # Same host, database and options as the application uses now.
        application = make_url(settings.DATABASE_URL).set(username=ROLE, password=password)
        if not report(engine_for(application)):
            raise RoleRefused(f"the role {ROLE} exists but is not restricted as designed; it was not put in use")
        print("DATABASE_URL=" + application.render_as_string(hide_password=False))
        return 0
    except RoleRefused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
    except Exception as error:
        # Database errors can quote the statement: print the kind only.
        original = getattr(error, "orig", error) if isinstance(error, SQLAlchemyError) else error
        state = getattr(original, "sqlstate", None)
        print(f"failed: {type(original).__name__}" + (f" (SQLSTATE {state})" if state else ""), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
