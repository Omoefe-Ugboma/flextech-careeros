"""
Purge accounts whose deletion grace period has ended (Feature H).

    python -m scripts.purge_deleted_accounts            # dry run: counts only
    python -m scripts.purge_deleted_accounts --execute  # erase (LOCKED)

--execute is refused unless ACCOUNT_PURGE_ENABLED=true, which the
configuration allows only when APP_ENV=test. Production cannot purge
until the product owner approves
docs/privacy/retention-and-deletion-policy.md and a reviewed change
lifts that lock.

Accounts under a legal hold (app/services/legal_hold.py) are never
purged; the dry run reports how many due requests are held.

Scheduling: the dry run is safe to run on a schedule (it changes
nothing). With --json it prints one machine-readable line for log-based
monitoring. See docs/deployment/purge-scheduling.md; scheduling it in
production is an operator action that needs approval.

Prints request ids and counts only, never personal data.
"""

import argparse
import json
import sys
from datetime import datetime, timezone

from app.core.config import settings
from app.core.database import SessionLocal
from app.services import account_deletion


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--execute", action="store_true", help="erase due accounts (locked outside APP_ENV=test)")
    parser.add_argument("--json", action="store_true", help="print one JSON line (for scheduled runs and alerts)")
    args = parser.parse_args(argv)

    if args.execute and not settings.ACCOUNT_PURGE_ENABLED:
        if args.json:
            print(json.dumps({"event": "account_purge", "mode": "execute", "outcome": "refused_locked"}))
        print("Refused: the account purge is locked until the retention policy is approved.", file=sys.stderr)
        return 2
    with SessionLocal() as db:
        report = account_deletion.purge(db, execute=args.execute)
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
                    "skipped": {str(k): v for k, v in report.skipped.items()},
                }
            )
        )
        return 0
    if not args.execute:
        print(
            f"Dry run: {report.due} deletion request(s) are due, {report.held} of them under a legal hold. "
            "Nothing was changed."
        )
        return 0
    print(f"Purged {len(report.completed)} of {report.due} due request(s): {report.completed}")
    for request_id, reason in report.skipped.items():
        print(f"Skipped request {request_id}: {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
