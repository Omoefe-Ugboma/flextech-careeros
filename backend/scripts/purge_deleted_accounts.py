"""
Purge accounts whose deletion grace period has ended (Feature H).

    python -m scripts.purge_deleted_accounts            # dry run: counts only
    python -m scripts.purge_deleted_accounts --execute  # erase (LOCKED)

--execute is refused unless ACCOUNT_PURGE_ENABLED=true, which the
configuration allows only when APP_ENV=test. Production cannot purge
until the product owner approves
docs/privacy/retention-and-deletion-policy.md and a reviewed change
lifts that lock.

Prints request ids and counts only, never personal data.
"""

import argparse
import sys

from app.core.config import settings
from app.core.database import SessionLocal
from app.services import account_deletion


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--execute", action="store_true", help="erase due accounts (locked outside APP_ENV=test)")
    args = parser.parse_args(argv)

    if args.execute and not settings.ACCOUNT_PURGE_ENABLED:
        print("Refused: the account purge is locked until the retention policy is approved.", file=sys.stderr)
        return 2
    with SessionLocal() as db:
        report = account_deletion.purge(db, execute=args.execute)
    if not args.execute:
        print(f"Dry run: {report.due} deletion request(s) are due. Nothing was changed.")
        return 0
    print(f"Purged {len(report.completed)} of {report.due} due request(s): {report.completed}")
    for request_id, reason in report.skipped.items():
        print(f"Skipped request {request_id}: {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
