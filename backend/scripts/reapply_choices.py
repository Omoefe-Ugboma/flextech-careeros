"""After restoring an older database: repeat the withdrawals and CV
deletions people made since that backup (app/services/choice_ledger.py).

    python -m scripts.reapply_choices            # shows how many; changes nothing
    python -m scripts.reapply_choices --execute

Run it inside the application's machine, before opening the site, and
before ``python -m scripts.purge_deleted_accounts --reapply``. Prints kinds
and ids only.
"""

import sys
from collections import Counter

from app.core.database import SessionLocal
from app.services import choice_ledger


def main(argv: list[str]) -> int:
    if argv not in ([], ["--execute"]):
        print("Usage: python -m scripts.reapply_choices [--execute]")
        return 2
    with SessionLocal() as db:
        if not argv:
            found = Counter(kind for kind, _ in choice_ledger.undone(db))
            print(f"Undone by the restore: {dict(found) or 'none'}. Nothing was changed.")
            return 0
        done, left = choice_ledger.reapply(db)
    print(f"Repeated: {dict(Counter(kind for kind, _ in done)) or 'none'}.")
    for (kind, record_id), reason in left.items():
        print(f"NOT repeated: {kind} {record_id}: {reason}")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
