"""Verify a recovery (database and CV files) against a manifest of the source.

    python -m scripts.verify_restore manifest --url-env SOURCE_DB_URL --storage storage/cvs --out before.json
    python -m scripts.verify_restore verify   --url-env RESTORED_DB_URL --storage storage/cvs --manifest before.json

The connection string is read from the environment variable you name,
never from the command line, and is never printed. Both commands read the
database in one REPEATABLE READ, READ ONLY transaction, and only read the
files, so they are safe to point at a live system and at a restored copy.
``--out -`` writes the manifest to standard output.

The manifest holds no personal data: the Alembic revision; for every
table its exact row count and one SHA-256 of all its rows; the definitions
of indexes, constraints and triggers (hashes for functions); the position
of every sequence; the installed extensions; and, with --storage, the id,
stored name, size and SHA-256 of every CV file.

``verify`` passes only when all of that matches. Files are also compared
with the restored rows themselves: every CV row needs its file, inside
the storage folder, with the size and type the row says. Files that no
row mentions are reported but do not fail the check.

* A manifest with CV files cannot be verified without --storage: a
  database alone is not a complete recovery, and is never called one.
* Without --storage on both sides the answer says "database only".
* --allow-newer-rows (a point-in-time restore taken after the manifest):
  counts may be higher but never lower, and contents are not compared.
* Manifests made before 24 December 2026 hold counts only. They still
  work, and the answer says what was not compared.

Not checked: grants (run ``python -m scripts.database_role check``).

Exit codes: 0 verified, 1 differences found, 2 usage or connection error.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from sqlalchemy import create_engine, make_url, text
from sqlalchemy.pool import NullPool

STORAGE_PREFIX = "storage/cvs"  # how the application stores file_path
MAX_LISTED = 20
_MAGIC = {"pdf": b"%PDF-", "docx": b"PK"}

# Text output must not depend on the server's or the user's settings.
_PLAIN_OUTPUT = (
    "SET LOCAL TimeZone = 'UTC'",
    "SET LOCAL DateStyle = 'ISO, YMD'",
    "SET LOCAL IntervalStyle = 'postgres'",
    "SET LOCAL bytea_output = 'hex'",
    "SET LOCAL extra_float_digits = 1",
)
# Definitions, by the name used in the messages. Extensions' own objects
# are left out. NOT NULL constraints too: PostgreSQL 18 began listing them.
_DEFINITIONS = {
    "index": """
        SELECT c.relname AS name, pg_get_indexdef(i.indexrelid) AS definition
        FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
        WHERE c.relnamespace = current_schema()::regnamespace AND i.indisvalid AND i.indisready""",
    "constraint": """
        SELECT c.relname || '.' || k.conname AS name, pg_get_constraintdef(k.oid) || ' validated=' || k.convalidated
        FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid
        WHERE k.connamespace = current_schema()::regnamespace AND k.contype <> 'n'""",
    "trigger definition": """
        SELECT c.relname || '.' || t.tgname AS name, pg_get_triggerdef(t.oid) || ' enabled=' || t.tgenabled::text
        FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid
        WHERE NOT t.tgisinternal AND c.relnamespace = current_schema()::regnamespace""",
    "function": """
        SELECT p.oid::regprocedure::text AS name, encode(sha256(convert_to(p.prosrc, 'UTF8')), 'hex')
        FROM pg_proc p
        WHERE p.pronamespace = current_schema()::regnamespace
          AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')""",
}

# A dump and restore makes PostgreSQL write the same rule another way:
# (ARRAY['a'::character varying])::text[] becomes ARRAY[('a'::character
# varying)::text]. Casts between text types and brackets are ignored.
_SPELLING = re.compile(r"::(character varying|text)(\(\d+\))?(\[\])?|[()\s]")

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


def _sha256(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _cv_files(rows, storage: Path) -> dict:
    """Every CV row with what is really on the disk, and the files that
    no row mentions. ``problem`` is set when the row and disk disagree."""
    root = storage.resolve()
    documents, mentioned = {}, set()
    for row in rows:
        stored = PurePosixPath(row.file_path.replace("\\", "/"))
        entry = {"file": stored.name, "size": row.file_size, "sha256": None, "problem": None}
        documents[str(row.id)] = entry
        path = root / stored.name
        if str(stored.parent) != STORAGE_PREFIX or path.resolve().parent != root:
            entry["problem"] = "its path is outside the CV storage folder"
            continue
        mentioned.add(stored.name)
        if not path.is_file():
            entry["problem"] = "file missing"
            continue
        size, kind = path.stat().st_size, row.file_type.lower().lstrip(".")
        with open(path, "rb") as handle:
            start = handle.read(5)
        if size != row.file_size:
            entry["problem"] = f"file has {size} bytes, the row says {row.file_size}"
        elif stored.suffix.lower() != f".{kind}" or not start.startswith(_MAGIC.get(kind, b"")):
            entry["problem"] = f"file is not the {kind} the row says"
        entry["sha256"] = _sha256(path)
    on_disk = {path.name for path in root.iterdir() if path.is_file() and path.name != ".gitkeep"}
    return {"documents": documents, "without_a_row": sorted(on_disk - mentioned)}


def collect(engine, storage: Path | None = None) -> dict:
    """The manifest of one system, the database from one read-only snapshot."""
    if storage is not None and not storage.is_dir():
        raise UsageError("the CV storage folder does not exist")
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        for setting in _PLAIN_OUTPUT:
            conn.execute(text(setting))
        schema = conn.execute(text("SELECT current_schema()")).scalar()
        tables = conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE' ORDER BY table_name"
            )
        ).scalars()
        counts, contents = {}, {}
        for table in tables:
            if not _IDENTIFIER.match(table):
                raise UsageError("unexpected table name in the schema")
            # The rows' own hashes, sorted: the order they are stored in
            # does not matter, one changed value does.
            counts[table], contents[table] = conn.execute(
                text(
                    "SELECT count(*), encode(sha256(coalesce(string_agg(h, ''::bytea ORDER BY h), ''::bytea)), 'hex') "
                    f"FROM (SELECT sha256(convert_to(t::text, 'UTF8')) AS h FROM \"{table}\" t) AS hashed"
                )
            ).one()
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
        definitions = {
            kind: {name: _SPELLING.sub("", definition) for name, definition in conn.execute(text(sql))}
            for kind, sql in _DEFINITIONS.items()
        }
        sequences = dict(
            map(
                tuple,
                conn.execute(
                    text("SELECT sequencename, last_value FROM pg_sequences WHERE schemaname = current_schema()")
                ),
            )
        )
        cv_rows = []
        if storage is not None and "cv_documents" in counts:
            cv_rows = conn.execute(
                text("SELECT id, file_path, file_size, file_type FROM cv_documents ORDER BY id")
            ).all()
        conn.rollback()
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "schema": schema,
        "alembic_revision": revision,
        "tables": counts,
        "triggers": triggers,
        "extensions": extensions,
        "contents": contents,
        "definitions": definitions,
        "sequences": sequences,
    }
    if storage is not None:
        manifest["cv_files"] = _cv_files(cv_rows, storage)
    return manifest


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
    if "contents" in expected:
        problems += _compare_details(expected, actual, allow_newer_rows)
    problems += _compare_files(expected.get("cv_files"), actual.get("cv_files"), allow_newer_rows)
    return problems


def _compare_details(expected: dict, actual: dict, allow_newer_rows: bool) -> list[str]:
    problems = []
    for table, digest in sorted(expected["contents"].items()):
        same_count = actual["tables"].get(table) == expected["tables"][table]
        if not allow_newer_rows and same_count and actual["contents"][table] != digest:
            problems.append(f"contents differ: {table} (or it changed between the manifest and the backup)")
    for kind, wanted in expected["definitions"].items():
        found = actual["definitions"][kind]
        for name, definition in sorted(wanted.items()):
            if name not in found:
                problems.append(f"{kind} missing or not valid: {name}")
            elif found[name] != definition:
                problems.append(f"{kind} differs: {name}")
    for name, position in sorted(expected["sequences"].items()):
        restored = actual["sequences"].get(name)
        if position is not None and (restored is None or restored < position):
            problems.append(f"sequence behind: {name} (new rows would collide with existing ones)")
    return problems


def _compare_files(expected: dict | None, actual: dict | None, allow_newer_rows: bool) -> list[str]:
    if actual is None:
        return ["CV files not checked: give --storage"] if expected is not None else []
    problems = []
    before = (expected or {}).get("documents", {})
    for number, entry in actual["documents"].items():
        source = before.get(number)
        if entry["problem"]:
            already = source is not None and source["problem"] == entry["problem"]
            problems.append(f"CV {number}: {entry['problem']}" + (" (already so when backed up)" if already else ""))
        elif source and source["sha256"] and entry["sha256"] != source["sha256"]:
            problems.append(f"CV {number}: file contents differ")
    if not allow_newer_rows:
        problems += [f"CV {number}: row missing" for number in before if number not in actual["documents"]]
    return problems


def notes(expected: dict, actual: dict) -> list[str]:
    """True things that do not fail the check but must be said."""
    said = []
    if "contents" not in expected:
        said.append("older manifest: contents, indexes, constraints and sequences were NOT compared")
    files = actual.get("cv_files")
    if files is None:
        return [*said, "DATABASE ONLY: CV files were NOT checked. This is not a complete recovery"]
    if "cv_files" not in expected:
        said.append("the manifest has no CV files: they were compared with the rows, not with the originals")
    if files["without_a_row"]:
        said.append(
            f"{len(files['without_a_row'])} file(s) belong to no CV row: uploaded after the database backup, "
            "or deleted before it. Review them; nobody can see or delete them in the application"
        )
    return said


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("manifest", help="record the source database's manifest")
    make.add_argument("--url-env", required=True, help="environment variable holding the source URL")
    make.add_argument("--out", required=True, help="manifest file to write, or - for standard output")
    make.add_argument("--storage", type=Path, help="folder with the CV files (storage/cvs)")
    check = sub.add_parser("verify", help="compare a restored database with a manifest")
    check.add_argument("--url-env", required=True, help="environment variable holding the restored URL")
    check.add_argument("--manifest", required=True)
    check.add_argument("--storage", type=Path, help="folder with the restored CV files (storage/cvs)")
    check.add_argument("--allow-newer-rows", action="store_true", help="point-in-time restore taken later")
    args = parser.parse_args(argv)

    engine = None
    expected = None
    try:
        if args.command == "verify":
            expected = _read_manifest(args.manifest)
        engine = _engine(args.url_env)
        actual = collect(engine, args.storage)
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
        written = json.dumps(actual, indent=2, sort_keys=True)
        if args.out == "-":
            print(written)
        else:
            Path(args.out).write_text(written, encoding="utf-8")
        files = actual.get("cv_files")
        print(
            f"manifest written: revision {actual['alembic_revision']}, {len(actual['tables'])} tables, "
            f"{sum(actual['tables'].values())} rows, {len(actual['triggers'])} triggers, "
            + (f"{len(files['documents'])} CV files" if files else "CV files NOT included"),
            file=sys.stderr if args.out == "-" else sys.stdout,
        )
        damaged = [
            f"CV {n}: {e['problem']}" for n, e in (files or {"documents": {}})["documents"].items() if e["problem"]
        ]
        if damaged:
            print("THE SOURCE IS ALREADY DAMAGED:", file=sys.stderr)
            for problem in damaged[:MAX_LISTED]:
                print(f"  - {problem}", file=sys.stderr)
            return 1
        return 0

    problems = compare(expected, actual, allow_newer_rows=args.allow_newer_rows)
    said = notes(expected, actual)
    if problems:
        print(f"RESTORE NOT VERIFIED: {len(problems)} problem(s)")
        for problem in problems[:MAX_LISTED]:
            print(f"  - {problem}")
        if len(problems) > MAX_LISTED:
            print(f"  - and {len(problems) - MAX_LISTED} more")
    else:
        full = "contents" in expected and not args.allow_newer_rows
        print(
            f"restore verified: revision {actual['alembic_revision']}, {len(actual['tables'])} tables, "
            f"row counts {'and contents ' if full else ''}match, {len(actual['triggers'])} triggers, extensions present"
        )
        if "cv_files" in actual:
            print(f"CV files verified: {len(actual['cv_files']['documents'])} rows have their file")
    for note in said:
        print(f"NOTE: {note}")
    if not problems and "cv_files" in actual and "cv_files" in expected:
        print("RECOVERY VERIFIED: database and CV files" + ("" if full else " (database contents not compared)"))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
