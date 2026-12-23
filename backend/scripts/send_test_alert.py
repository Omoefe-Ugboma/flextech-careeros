"""Send one test alert to ALERT_WEBHOOK_URL.

    python -m scripts.send_test_alert

Proves that the address works before a real problem needs it. The
address is never printed. Exit code 0 only if the receiver accepted it;
a person must still confirm that the message arrived where they look.
"""

import os
import sys

from app.core import alerts
from app.core.config import settings


def main() -> int:
    if not settings.ALERT_WEBHOOK_URL:
        print("ALERT_WEBHOOK_URL is not set: alerts are only written to the log.")
        return 2
    kind = alerts.CONDITIONS["test"]
    accepted = alerts._post(
        settings.ALERT_WEBHOOK_URL,
        {
            "text": f"[TEST] CareerOS: {kind.text}. First step: {kind.action}.",
            "condition": "test",
            "count": 1,
            "machine": os.environ.get("FLY_MACHINE_ID"),
        },
    )
    print("Accepted. Check that the message arrived." if accepted else "NOT accepted: check the address.")
    return 0 if accepted else 1


if __name__ == "__main__":
    sys.exit(main())
