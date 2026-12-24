"""Is a database exactly what a backup's manifest says? Read-only.

    python deploy/compare_with_backup.py --url-env NAME --manifest FILE [--columns SHA256]

Used by compare-production.sh and check-backup-copy.sh. Stricter than
``scripts.verify_restore verify``: nothing may be missing, different OR
extra. Compared: Alembic revision, tables, row counts, a fingerprint of all
rows, indexes, constraints, triggers, functions, sequence positions and
extensions. Columns (order, type, NOT NULL, default) are not in the manifest,
so their fingerprint is printed, and compared when --columns gives the one
read from the restored backup.

--require-quiet N proves that nothing writes: PostgreSQL gives every
transaction that writes a number, and reading never takes one. The number
after the last finished one is read, N seconds pass, the comparison runs,
and it is read again. It must not have moved. An unfinished writer does not
move it, so before and after, no session on the server may hold a number
(backend_xid), no transaction may be prepared, and no other session may have any transaction open in this database: one that has
only read so far could still write.

It reads in READ ONLY transactions and prints names and counts, never data
or the connection string. Exit: 0 exact match, 1 differences, 2 error.
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from scripts import verify_restore as vr
from sqlalchemy import text

PLURAL = {
    "index": "indexes",
    "constraint": "constraints",
    "trigger definition": "triggers",
    "function": "functions",
}

COLUMNS = """
    SELECT c.relname, row_number() OVER (PARTITION BY c.oid ORDER BY a.attnum), a.attname,
           format_type(a.atttypid, a.atttypmod), a.attnotnull, a.attidentity::text, a.attgenerated::text,
           coalesce(pg_get_expr(d.adbin, d.adrelid), '')
    FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
    LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
    WHERE c.relnamespace = current_schema()::regnamespace AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped
    ORDER BY 1, 2"""


def columns(engine) -> tuple[int, str]:
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        rows = [[*map(str, row[:-1]), vr._SPELLING.sub("", row[-1])] for row in conn.execute(text(COLUMNS))]
        conn.rollback()
    return len(rows), hashlib.sha256(json.dumps(rows).encode()).hexdigest()


ACTIVITY = """
    SELECT pg_snapshot_xmax(s)::text::bigint AS next_transaction,
           (SELECT count(*) FROM pg_stat_activity WHERE pid <> pg_backend_pid() AND backend_xid IS NOT NULL)
             + (SELECT count(*) FROM pg_prepared_xacts) AS open_writers,
           (SELECT count(*) FROM pg_stat_activity
            WHERE datname = current_database() AND pid <> pg_backend_pid()
              AND backend_type = 'client backend' AND xact_start IS NOT NULL) AS open_transactions,
           pg_has_role(current_user, 'pg_read_all_stats', 'USAGE') AS sees_all_sessions
    FROM pg_current_snapshot() s"""


def activity(engine):
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        row = conn.execute(text(ACTIVITY)).one()
        conn.rollback()
    return row


def writes(before, after) -> list[str]:
    found = []
    if not (before.sees_all_sessions and after.sees_all_sessions):
        found.append("writes: this role cannot see other sessions, so nothing is proven")
    if after.next_transaction != before.next_transaction:
        found.append(f"writes: {after.next_transaction - before.next_transaction} new writing transaction(s)")
    for when, seen in (("before", before), ("after", after)):
        if seen.open_writers:
            found.append(f"writes: {seen.open_writers} writing transaction(s) open {when} the comparison")
        if seen.open_transactions:
            found.append(f"writes: {seen.open_transactions} other session(s) in a transaction {when} the comparison")
    return found


def differences(expected: dict, actual: dict) -> list[str]:
    found = []
    for key in sorted((expected.keys() | actual.keys()) - {"created_at", "cv_files"}):
        a, b = expected.get(key), actual.get(key)
        if a == b:
            continue
        if isinstance(a, dict) and isinstance(b, dict):
            for name in sorted(a.keys() | b.keys()):
                x, y = a.get(name), b.get(name)
                if x == y:
                    continue
                if isinstance(x, dict) and isinstance(y, dict):
                    found += [f"{name}: {n}" for n in sorted(x.keys() | y.keys()) if x.get(n) != y.get(n)]
                else:
                    found.append(f"{key}: {name}")
        else:
            found.append(key)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url-env", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--columns")
    parser.add_argument("--require-quiet", type=int, metavar="SECONDS")
    args = parser.parse_args()
    try:
        expected = vr._read_manifest(args.manifest)
        if not {"contents", "definitions", "sequences"} <= expected.keys():
            raise vr.UsageError("this manifest is too old for an exact comparison")
        engine = vr._engine(args.url_env)
        before = activity(engine)
        time.sleep(args.require_quiet or 0)
        actual = vr.collect(engine)
        count, fingerprint = columns(engine)
        after = activity(engine)
        engine.dispose()
    except vr.UsageError as exc:
        print(exc)
        return 2
    except Exception as exc:  # noqa: BLE001  (a driver's message can name the host)
        print(f"could not read the database ({type(exc).__name__})")
        return 2
    found = differences(expected, actual)
    if args.columns and args.columns != fingerprint:
        found.append("columns: order, type, NOT NULL or default")
    kinds = ", ".join(f"{len(v)} {PLURAL[k]}" for k, v in actual["definitions"].items())
    print(
        f"revision {actual['alembic_revision']}, {len(actual['tables'])} tables, {sum(actual['tables'].values())} rows"
    )
    print(f"{kinds}, {len(actual['sequences'])} sequences, {len(actual['extensions'])} extensions, {count} columns")
    print(f"columns fingerprint: {fingerprint}" + ("" if args.columns else " (not compared)"))
    if args.require_quiet is not None:
        active = writes(before, after)
        found += active
        if not active:
            print(
                f"no write in {args.require_quiet} seconds and during the comparison, no open transaction"
                f" (next transaction: {after.next_transaction})"
            )
    for name in found[:40]:
        print(f"  DIFFERENT {name}")
    print("EXACT MATCH" if not found else f"NOT A MATCH: {len(found)} difference(s)")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
