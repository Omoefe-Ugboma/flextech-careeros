"""Operational alerts (monitoring that does not depend on someone
reading the logs).

Three conditions raise an alert:

* ``server_errors``: ALERT_5XX_THRESHOLD unexpected server errors within
  ALERT_WINDOW_SECONDS, in this process (503 is excluded: it is a
  deliberate "busy" or "not configured" answer);
* ``database_unreachable``: the readiness check failed;
* ``email_undeliverable``: an organisation notice was given up on;
* ``email_share_used``: today's share of registration or password-reset
  emails is used up (services/auth/rate_limits.py);
* ``ai_budget_warning`` and ``ai_budget_reached``: AI spending passed 80%
  of a limit, or a limit refused a request (integrations/ai_budget.py).

Every alert is logged as an ``ops_alert`` ERROR line. When
ALERT_WEBHOOK_URL is set it is also posted there as JSON with a ``text``
field (the format Slack-compatible webhooks accept). Each condition
alerts at most once per ALERT_COOLDOWN_SECONDS.

An alert carries the condition, a count and the machine id: never a
path, address, message or stack trace. Posting happens in a daemon
thread and never fails, delays or changes a request. A process that is
down cannot alert: an external uptime check on /health/ready is still
needed (docs/operations/monitoring-and-incident-response.md).
"""

import logging
import os
import threading
import time
from collections import deque

import httpx

from app.core.config import settings

logger = logging.getLogger("app.ops")

TIMEOUT_SECONDS = 5.0

MESSAGES = {
    "server_errors": "CareerOS: {count} server errors in {window} s",
    "database_unreachable": "CareerOS: the readiness check cannot reach the database",
    "email_undeliverable": "CareerOS: {count} organisation notice(s) could not be delivered",
    "email_share_used": "CareerOS: today's share of registration or password-reset emails is used up",
    "ai_budget_warning": "CareerOS: AI spending has passed 80% of its daily or monthly limit",
    "ai_budget_reached": "CareerOS: AI requests are refused: the daily or monthly spending limit is reached",
}


def _post(url: str, payload: dict) -> None:
    """Never raises, and never logs the URL (it is a credential)."""
    try:
        # Redirects are not followed (httpx's default).
        response = httpx.post(url, json=payload, timeout=TIMEOUT_SECONDS)
        if response.status_code >= 300:
            logger.warning("Alert webhook refused the alert", extra={"provider_status_code": response.status_code})
    except Exception as exc:  # noqa: BLE001
        logger.warning("Alert webhook unreachable", extra={"error_type": type(exc).__name__})


def _post_in_background(url: str, payload: dict) -> None:
    threading.Thread(target=_post, args=(url, payload), name="ops-alert", daemon=True).start()


class AlertMonitor:
    def __init__(self, clock=time.monotonic, deliver=None) -> None:
        self._clock = clock
        self._deliver = deliver or _post_in_background
        self._lock = threading.Lock()
        self._errors: deque[float] = deque()
        self._last: dict[str, float] = {}

    def record_response(self, status_code: int) -> None:
        if status_code < 500 or status_code == 503:
            return
        now = self._clock()
        with self._lock:
            self._errors.append(now)
            while self._errors and self._errors[0] <= now - settings.ALERT_WINDOW_SECONDS:
                self._errors.popleft()
            count = len(self._errors)
        if count >= settings.ALERT_5XX_THRESHOLD:
            self.raise_alert("server_errors", count=count)

    def raise_alert(self, condition: str, count: int = 1) -> bool:
        """Log and send one alert, unless this condition is cooling down."""
        text = MESSAGES[condition].format(count=count, window=settings.ALERT_WINDOW_SECONDS)
        now = self._clock()
        with self._lock:
            last = self._last.get(condition)
            if last is not None and now - last < settings.ALERT_COOLDOWN_SECONDS:
                return False
            self._last[condition] = now
        payload = {"text": text, "condition": condition, "count": count, "machine": os.environ.get("FLY_MACHINE_ID")}
        logger.error("ops_alert", extra={"condition": condition, "count": count})
        if settings.ALERT_WEBHOOK_URL:
            self._deliver(settings.ALERT_WEBHOOK_URL, payload)
        return True


monitor = AlertMonitor()
