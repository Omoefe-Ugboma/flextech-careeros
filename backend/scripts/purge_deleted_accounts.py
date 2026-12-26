"""
Purge accounts whose deletion grace period has ended (Feature H).

    python -m scripts.purge_deleted_accounts            # dry run: counts only
    python -m scripts.purge_deleted_accounts --execute  # erase (LOCKED)
    python -m scripts.purge_deleted_accounts --reapply  # after a restore

--reapply looks at the accounts already erased (app/services/
erasure_ledger.py) that a restored, older database brought back; with
--execute it erases them again. Run it before opening the site.

--execute is refused unless ACCOUNT_PURGE_ENABLED=true, which the
configuration allows outside APP_ENV=test only once the product owner has
approved docs/privacy/retention-and-deletion-policy.md and a reviewed
change records that (app/core/release_controls.py).

When enabled, the application also purges by itself (app/main.py). Run
this inside the application's own machine: the CV files are on its
volume, and a separate machine would erase the rows but not the files.

Accounts under a legal hold (app/services/legal_hold.py) are never
purged; the dry run reports how many due requests are held.

With --json it prints one machine-readable line. See
docs/deployment/purge-scheduling.md.

Prints request ids and counts only, never personal data.
"""

import argparse
import json
import sys
from datetime import datetime, timezone

from app.core.config import settings
from app.core.database import SessionLocal
from app.services import account_deletion, retention


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--execute", action="store_true", help="erase due accounts (locked outside APP_ENV=test)")
    parser.add_argument("--reapply", action="store_true", help="accounts brought back by a restored database")
    parser.add_argument("--json", action="store_true", help="print one JSON line (for scheduled runs and alerts)")
    args = parser.parse_args(argv)

    if args.execute and not settings.ACCOUNT_PURGE_ENABLED:
        if args.json:
            print(json.dumps({"event": "account_purge", "mode": "execute", "outcome": "refused_locked"}))
        print("Refused: the account purge is locked until the retention policy is approved.", file=sys.stderr)
        return 2
    with SessionLocal() as db:
        if args.execute:
            account_deletion.finish_earlier(db)
        action = account_deletion.reapply if args.reapply else account_deletion.purge
        report = action(db, execute=args.execute)
        other = {} if args.reapply else retention.apply(db, execute=args.execute)
    if args.json:
        print(
            json.dumps(
                {
                    "event": "account_purge",
                    "mode": "execute" if args.execute else "dry_run",
                    "at": datetime.now(timezone.utc).isoformat(),
                    "due": report.due,
                    "held": report.held,
                    "completed": report.completed,
                    "other_records": other,
                    "skipped": {str(k): v for k, v in report.skipped.items()},
                }
            )
        )
        return 0
    if not args.execute:
        print(
            f"Dry run: {report.due} "
            + ("erased account(s) are back" if args.reapply else "deletion request(s) are due")
            + f", {report.held} of them under a legal hold. "
            "Nothing was changed."
        )
        if other:
            print(f"Other records past their period: {other}")
        return 0
    print(f"Purged {len(report.completed)} of {report.due} due request(s): {report.completed}")
    if other:
        print(f"Other records removed: {other}")
    for request_id, reason in report.skipped.items():
        print(f"Skipped request {request_id}: {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
