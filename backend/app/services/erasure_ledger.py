"""A list of erased accounts, kept outside the database.

Restoring an older database backup brings erased accounts back. This
file, on the volume next to the CV files, says which ones to erase
again: ``python -m scripts.purge_deleted_accounts --reapply --execute``.

Each line holds the account's id and creation time and when it was
erased: no name, address or content. The creation time is compared too,
because after a restore a NEW account can receive an erased one's id.
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

LEDGER = Path("storage/ops/erased-accounts.jsonl")


def _stamp(value: datetime) -> str:
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


def add(user_id: int, account_created_at: datetime, erased_at: datetime) -> None:
    """Raises OSError if it cannot be written; the caller tries again later."""
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(
        {"user_id": user_id, "account_created_at": _stamp(account_created_at), "erased_at": _stamp(erased_at)}
    )
    with LEDGER.open("a", encoding="utf-8") as file:
        file.write(line + "\n")
        file.flush()
        os.fsync(file.fileno())


def entries(path: Path | None = None) -> list[tuple[int, datetime]]:
    """(user id, account creation time). A damaged line stops the read:
    skipping it silently would leave someone's data restored."""
    path = path or LEDGER
    if not path.exists():
        return []
    found = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            found.append((int(row["user_id"]), datetime.fromisoformat(row["account_created_at"])))
        except (ValueError, KeyError, TypeError):
            raise ValueError(f"Line {number} of the erasure ledger cannot be read.") from None
    return found
