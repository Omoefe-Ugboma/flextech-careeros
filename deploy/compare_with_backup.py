"""Is a database exactly what a backup's manifest says? Read-only.

    python deploy/compare_with_backup.py --url-env NAME --manifest FILE [--columns SHA256]

Used by compare-production.sh and check-backup-copy.sh. Stricter than
``scripts.verify_restore verify``: nothing may be missing, different OR
extra. Compared: Alembic revision, tables, row counts, a fingerprint of all
rows, indexes, constraints, triggers, functions, sequence positions and
extensions. Columns (order, type, NOT NULL, default) are not in the manifest,
so their fingerprint is printed, and compared when --columns gives the one
read from the restored backup.

--require-quiet N proves that nothing writes to this database. PostgreSQL
counts every row inserted, updated or deleted per database, system tables
(so CREATE, ALTER, TRUNCATE) and rolled-back work included. The counts are
read, N seconds pass, the comparison runs, and they are read again: they
must not have moved. They are published when a transaction ends, at most 10
seconds late, so the last reading waits 11. Unfinished transactions are not
in them yet, so at every reading no other session may have a transaction
open here, not even one that has only read, and none may be prepared.
The server's own transaction number is printed but not judged: Neon's health
monitor writes to its separate database "postgres" every 45 seconds.

--migrated REVISION is for the moment after the migrations, before the
application starts: the database must be at that revision and may hold MORE
than the backup (new tables), but everything in the backup must be there
unchanged. A write that slipped in before the migrations shows up here.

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


SETTLE = 11  # seconds; PGSTAT_IDLE_INTERVAL is 10

ACTIVITY = """
    SELECT d.tup_inserted, d.tup_updated, d.tup_deleted, d.stats_reset,
           pg_postmaster_start_time() AS server_started,
           (SELECT count(*) FROM pg_stat_activity
            WHERE datname = current_database() AND pid <> pg_backend_pid() AND backend_xid IS NOT NULL) AS open_writers,
           (SELECT count(*) FROM pg_stat_activity
            WHERE datname = current_database() AND pid <> pg_backend_pid()
              AND backend_type = 'client backend' AND xact_start IS NOT NULL) AS open_transactions,
           (SELECT count(*) FROM pg_prepared_xacts WHERE database = current_database()) AS prepared,
           pg_has_role(current_user, 'pg_read_all_stats', 'USAGE') AND current_setting('track_counts')::bool AS can_see,
           pg_snapshot_xmax(pg_current_snapshot())::text::bigint AS next_transaction
    FROM pg_stat_database d WHERE d.datname = current_database()"""


def activity(engine):
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        row = conn.execute(text(ACTIVITY)).one()
        conn.rollback()
    return row


def writes(before, compared, settled) -> list[str]:
    found = []
    readings = {"before": before, "right after": compared, "11 seconds after": settled}
    if not all(seen.can_see for seen in readings.values()):
        found.append("writes: this role cannot see all activity, so nothing is proven")
    if len({(seen.server_started, seen.stats_reset) for seen in readings.values()}) > 1:
        found.append("writes: the server or its counts restarted, so nothing is proven")
    for column, name in (("tup_inserted", "inserted"), ("tup_updated", "updated"), ("tup_deleted", "deleted")):
        moved = getattr(settled, column) - getattr(before, column)
        if moved:
            found.append(f"writes: {moved} row(s) {name}")
    for when, seen in readings.items():
        for column, name in (
            ("open_writers", "open transaction(s) that wrote"),
            ("open_transactions", "other session(s) in a transaction"),
            ("prepared", "prepared transaction(s)"),
        ):
            if getattr(seen, column):
                found.append(f"writes: {getattr(seen, column)} {name}, {when} the comparison")
    return found


def differences(expected: dict, actual: dict, migrated: str | None = None) -> list[str]:
    found = []
    if migrated:
        expected = {**expected, "alembic_revision": migrated}
        # The revision is also the one row of alembic_version.
        actual = {
            **actual,
            "contents": {**actual["contents"], "alembic_version": expected["contents"].get("alembic_version")},
        }
    for key in sorted((expected.keys() | actual.keys()) - {"created_at", "cv_files"}):
        a, b = expected.get(key), actual.get(key)
        if a == b:
            continue
        if isinstance(a, dict) and isinstance(b, dict):
            for name in sorted(a.keys() | b.keys()):
                x, y = a.get(name), b.get(name)
                if x == y or (migrated and x is None):
                    continue
                if isinstance(x, dict) and isinstance(y, dict):
                    found += [
                        f"{name}: {n}"
                        for n in sorted(x.keys() if migrated else x.keys() | y.keys())
                        if x.get(n) != y.get(n)
                    ]
                else:
                    found.append(f"{key}: {name}")
        elif migrated and isinstance(a, list) and isinstance(b, list):
            found += [f"{key}: {x}" for x in a if x not in b]
        else:
            found.append(key)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url-env", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--columns")
    parser.add_argument("--migrated", metavar="REVISION")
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
        compared = activity(engine)
        if args.require_quiet is not None:
            time.sleep(SETTLE)
        settled = activity(engine)
        engine.dispose()
    except vr.UsageError as exc:
        print(exc)
        return 2
    except Exception as exc:  # noqa: BLE001  (a driver's message can name the host)
        print(f"could not read the database ({type(exc).__name__})")
        return 2
    found = differences(expected, actual, args.migrated)
    if args.columns and args.columns != fingerprint:
        found.append("columns: order, type, NOT NULL or default")
    kinds = ", ".join(f"{len(v)} {PLURAL[k]}" for k, v in actual["definitions"].items())
    print(
        f"revision {actual['alembic_revision']}, {len(actual['tables'])} tables, {sum(actual['tables'].values())} rows"
    )
    print(f"{kinds}, {len(actual['sequences'])} sequences, {len(actual['extensions'])} extensions, {count} columns")
    print(f"columns fingerprint: {fingerprint}" + ("" if args.columns else " (not compared)"))
    if args.require_quiet is not None:
        active = writes(before, compared, settled)
        found += active
        if not active:
            print(f"no row written in {args.require_quiet} seconds, the comparison and {SETTLE} seconds after it;")
            elsewhere = settled.next_transaction - before.next_transaction
            print(f"no open transaction ({elsewhere} write(s) in other databases of the server)")
    for name in found[:40]:
        print(f"  DIFFERENT {name}")
    matches = "UNCHANGED: everything in the backup is still there" if args.migrated else "EXACT MATCH"
    print(matches if not found else f"NOT A MATCH: {len(found)} difference(s)")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
