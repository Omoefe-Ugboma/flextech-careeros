"""Verify a database restore against a manifest of the source (Phase 3, P5).

    python -m scripts.verify_restore manifest --url-env SOURCE_DB_URL --out before.json
    python -m scripts.verify_restore verify   --url-env RESTORED_DB_URL --manifest before.json

The connection string is read from the environment variable you name,
never from the command line, and is never printed. Both commands run in
one REPEATABLE READ, READ ONLY transaction: every count comes from the
same snapshot even while the source is in use, and nothing changes, so they are safe to point
at production (the manifest) and at a restored copy (the check).

The manifest holds no data: the Alembic revision, every table in the
schema with its exact row count, the enabled triggers (the append-only
guards among them) and the installed extensions. ``verify`` passes when the restore has the same
revision, the same tables with the same counts, every guard trigger and
every extension. With ``--allow-newer-rows`` (a point-in-time restore
taken after the manifest), counts may be higher but never lower.

It compares counts, not contents: it does not detect altered values, and
does not check indexes, constraints, sequences or grants.

Exit codes: 0 verified, 1 differences found, 2 usage or connection error.
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

from sqlalchemy import create_engine, make_url, text
from sqlalchemy.pool import NullPool

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")


class UsageError(Exception):
    """A mistake in how the script was called; the message is safe to print."""


def _engine(url_env: str):
    value = os.environ.get(url_env)
    if not value:
        raise UsageError(f"environment variable {url_env} is not set")
    url = make_url(value)
    if url.drivername in ("postgresql", "postgres"):  # as Neon's console shows it
        url = url.set(drivername="postgresql+psycopg")
    return create_engine(url, poolclass=NullPool, hide_parameters=True)


def collect(engine) -> dict:
    """The manifest of one database, from one read-only snapshot."""
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        schema = conn.execute(text("SELECT current_schema()")).scalar()
        tables = conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE' ORDER BY table_name"
            )
        ).scalars()
        counts = {}
        for table in tables:
            if not _IDENTIFIER.match(table):
                raise UsageError("unexpected table name in the schema")
            counts[table] = conn.execute(text(f'SELECT count(*) FROM "{table}"')).scalar()
        revision = (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            if "alembic_version" in counts
            else None
        )
        triggers = sorted(
            f"{row.table}.{row.name}"
            for row in conn.execute(
                text(
                    "SELECT c.relname AS table, t.tgname AS name FROM pg_trigger t "
                    "JOIN pg_class c ON c.oid = t.tgrelid "
                    "WHERE NOT t.tgisinternal AND t.tgenabled IN ('O', 'A') AND c.relnamespace = current_schema()::regnamespace"
                )
            )
        )
        extensions = sorted(conn.execute(text("SELECT extname FROM pg_extension")).scalars())
        conn.rollback()
    return {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "schema": schema,
        "alembic_revision": revision,
        "tables": counts,
        "triggers": triggers,
        "extensions": extensions,
    }


def _read_manifest(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            manifest = json.load(handle)
    except (OSError, ValueError):
        raise UsageError("the manifest could not be read") from None
    if not isinstance(manifest, dict) or not {"alembic_revision", "tables", "triggers", "extensions"} <= set(manifest):
        raise UsageError("the manifest is not one this script wrote")
    return manifest


def compare(expected: dict, actual: dict, *, allow_newer_rows: bool = False) -> list[str]:
    """Differences between a manifest and a restored database (no data)."""
    problems = []
    if actual["alembic_revision"] != expected["alembic_revision"]:
        problems.append(f"alembic revision is {actual['alembic_revision']}, expected {expected['alembic_revision']}")
    for table in sorted(set(expected["tables"]) - set(actual["tables"])):
        problems.append(f"table missing: {table}")
    for table in sorted(set(actual["tables"]) - set(expected["tables"])):
        problems.append(f"unexpected table: {table}")
    for table, count in sorted(expected["tables"].items()):
        restored = actual["tables"].get(table)
        if restored is None:
            continue
        if restored < count or (restored > count and not allow_newer_rows):
            problems.append(f"row count differs: {table} has {restored}, expected {count}")
    for trigger in sorted(set(expected["triggers"]) - set(actual["triggers"])):
        problems.append(f"trigger missing or disabled: {trigger}")
    for extension in sorted(set(expected["extensions"]) - set(actual["extensions"])):
        problems.append(f"extension missing: {extension}")
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("manifest", help="record the source database's manifest")
    make.add_argument("--url-env", required=True, help="environment variable holding the source URL")
    make.add_argument("--out", required=True, help="manifest file to write")
    check = sub.add_parser("verify", help="compare a restored database with a manifest")
    check.add_argument("--url-env", required=True, help="environment variable holding the restored URL")
    check.add_argument("--manifest", required=True)
    check.add_argument("--allow-newer-rows", action="store_true", help="point-in-time restore taken later")
    args = parser.parse_args(argv)

    engine = None
    expected = None
    try:
        if args.command == "verify":
            expected = _read_manifest(args.manifest)
        engine = _engine(args.url_env)
        actual = collect(engine)
    except UsageError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        # The error class only: a driver message can contain the host or user.
        print(f"could not read the database ({type(exc).__name__})", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.dispose()

    if args.command == "manifest":
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(actual, handle, indent=2, sort_keys=True)
        print(
            f"manifest written: revision {actual['alembic_revision']}, {len(actual['tables'])} tables, "
            f"{sum(actual['tables'].values())} rows, {len(actual['triggers'])} triggers"
        )
        return 0

    problems = compare(expected, actual, allow_newer_rows=args.allow_newer_rows)
    if problems:
        print("RESTORE NOT VERIFIED:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(
        f"restore verified: revision {actual['alembic_revision']}, {len(actual['tables'])} tables, "
        f"row counts match, {len(actual['triggers'])} triggers, extensions present"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
