"""
Run one crash-recovery pass for abandoned processing claims.

    python -m scripts.recover_processing

Use it from cron or by hand, for example when the in-app recovery
worker is disabled (PROCESSING_RECOVERY_ENABLED=false). It is safe to
run at the same time as the application or another copy of itself:
every reclaim is a guarded compare-and-set.

Prints counts only, never record content. Ctrl+C stops at the next
safe point without writing anything more.
"""

import sys
import threading

from app.core.config import settings
from app.core.logging_config import configure_logging
from app.services.processing.recovery import RecoveryResult, run_recovery_pass


def main() -> int:
    configure_logging(settings.LOG_LEVEL, settings.LOG_FORMAT)

    stop = threading.Event()
    outcome: dict = {}

    def target() -> None:
        try:
            outcome["result"] = run_recovery_pass(stop_event=stop)
        except Exception as exc:
            outcome["error"] = exc

    # The pass runs in a worker thread so Ctrl+C (delivered to the main
    # thread) can request a cooperative stop.
    worker = threading.Thread(target=target, name="processing-recovery", daemon=True)
    worker.start()

    try:
        while worker.is_alive():
            worker.join(0.5)
    except KeyboardInterrupt:
        stop.set()
        worker.join(settings.PROCESSING_RECOVERY_SHUTDOWN_GRACE_SECONDS)

    if "error" in outcome:
        print(f"Recovery failed: {type(outcome['error']).__name__}")
        return 1

    result: RecoveryResult | None = outcome.get("result")

    if result is None:
        print("Recovery interrupted before finishing.")
        return 1

    print(
        f"scanned={result.scanned} recovered={result.recovered} "
        f"finalized={result.finalized} skipped={result.skipped} "
        f"errors={result.errors} cancelled={result.cancelled}"
    )

    return 1 if result.errors or result.cancelled else 0


if __name__ == "__main__":
    sys.exit(main())
