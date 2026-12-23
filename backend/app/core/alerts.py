"""Operational alerts: telling a person that something is wrong.

``CONDITIONS`` lists everything that can raise an alert, how serious it
is and what to do first. Guide:
docs/operations/monitoring-and-incident-response.md

How a problem becomes an alert
* ``raise_alert(name)``: one occurrence is enough.
* ``failed(name)``: alerts after ``in_a_row`` failures without a success
  between them, or ``in_window`` failures within ALERT_WINDOW_SECONDS.
  The first catches a complete failure on a quiet site, the second a
  partial failure on a busy one.
* ``worked(name)``: ends the run of failures. If an alert was sent and
  the window holds no failure any more, one RESOLVED message follows.

No storms: a condition repeats after ALERT_COOLDOWN_SECONDS, then 4 and
16 times that, and says how many it held back.

Reliable: an alert is kept until the webhook accepts it and is retried
for a day. Cooldowns and unsent alerts are saved in ALERT_STATE_DIR, so
a restart neither loses nor repeats them. That directory also holds a
marker while the application runs: finding it at start-up means the last
run ended without shutting down (a crash, or the memory limit).

Private: a message is fixed text, a count, the machine id and at most
one ``detail`` that this code chose (a reason code or a route such as
``/api/v1/jobs/{job_id}``). Never a message from an exception, an
address, a request id (visitors can choose it) or user content.

Nothing here ever raises into, or waits for, the code that reports. A
process that is down cannot alert: an outside monitor is still needed.
"""

import json
import logging
import os
import re
import signal
import threading
import time
from collections import deque
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.core.config import settings

logger = logging.getLogger("app.ops")

TIMEOUT_SECONDS = 5.0
RETRY_SECONDS = (2, 10, 60, 300, 900)  # the last one repeats
GIVE_UP_SECONDS = 24 * 3600
MAX_UNSENT = 50
_DETAIL = re.compile(r"[A-Za-z0-9_./{}:-]{1,100}")

CRITICAL, WARNING = "CRITICAL", "WARNING"


@dataclass(frozen=True)
class Condition:
    severity: str
    text: str
    action: str
    in_a_row: int | None = None  # None: only the number in the window counts
    in_window: int = 1


# "action" is the first step; the guide has the rest under the same name.
CONDITIONS = {
    "unclean_restart": Condition(
        CRITICAL,
        "the application stopped without shutting down and has started again (a crash, or out of memory)",
        "check the logs just before the restart, and `fly status`",
    ),
    "database_unreachable": Condition(
        CRITICAL,
        "the database cannot be reached",
        "check Neon's status page and the project's compute allowance",
        in_window=3,
    ),
    "memory_low": Condition(
        CRITICAL,
        "the machine is almost out of memory",
        "look for many sign-ins or CV uploads at once; set CV_PARSE_MAX_PROCESSES=1 if it continues",
    ),
    "workers_exhausted": Condition(
        CRITICAL,
        "every worker is busy and requests are waiting",
        "look for slow requests (duration_ms) and Database busy in the logs",
    ),
    "server_errors": Condition(
        CRITICAL,
        "{count} server errors in {window} s",
        "search the logs for ERROR; roll back if it began with a release",
        in_window=5,  # ALERT_5XX_THRESHOLD
    ),
    "server_error": Condition(
        WARNING,
        "an unexpected server error",
        "search the logs for ERROR lines at this time",
    ),
    "server_busy": Condition(
        WARNING,
        "{count} requests were turned away because the server is at its limits",
        "search the logs for `Password check refused` or `Database busy`",
        in_window=10,
    ),
    "background_work_failing": Condition(
        WARNING,
        "background work (recovery of interrupted jobs, or organisation emails) is failing",
        "search the logs for `Processing recovery` and `Outbox`",
        in_a_row=3,
        in_window=5,
    ),
    "storage_low": Condition(
        WARNING,
        "the volume that holds CV files is almost full",
        "check its size with `fly volumes list` before uploads start to fail",
    ),
    "cv_reading_failing": Condition(
        WARNING,
        "{count} uploaded CVs could not be read",
        "search the logs for `CV text extraction failed`: a fault here, or crafted files",
        in_a_row=5,
        in_window=5,
    ),
    "ai_refused": Condition(
        WARNING,
        "OpenAI refuses every request",
        "check the key, the spending limit and the model in OpenAI's console",
    ),
    "ai_failing": Condition(
        WARNING,
        "{count} AI requests failed",
        "check OpenAI's status page; everything except AI keeps working",
        in_a_row=3,
        in_window=5,
    ),
    "email_refused": Condition(
        CRITICAL,
        "Resend refuses every email, so nobody can verify an account or reset a password",
        "check the API key, the sender's domain and the daily quota in Resend",
    ),
    "email_failing": Condition(
        WARNING,
        "{count} emails could not be sent",
        "check Resend's status page and logs",
        in_a_row=3,
        in_window=5,
    ),
    "email_undeliverable": Condition(
        WARNING,
        "{count} organisation notice(s) could not be delivered",
        "contact the organisation directly: it is not retried again",
    ),
    "email_share_used": Condition(
        WARNING,
        "today's share of registration or password-reset emails is used up",
        "look for mass sign-ups",
    ),
    "ai_budget_warning": Condition(
        WARNING,
        "AI spending has passed 80% of its daily or monthly limit",
        "run `python -m scripts.ai_spend`",
    ),
    "ai_budget_reached": Condition(
        WARNING,
        "AI requests are refused: the daily or monthly spending limit is reached",
        "run `python -m scripts.ai_spend`",
    ),
    "configuration_error": Condition(
        CRITICAL,
        "a feature is switched off because a setting is missing or wrong",
        "search the logs for `Configuration error`: it names the setting",
    ),
    "test": Condition(WARNING, "this is a test alert", "nothing to do"),
}


# --- Delivery ---------------------------------------------------------------


def _post(url: str, payload: dict) -> bool:
    """True once the webhook has accepted it. Never raises, and never
    logs the URL (it is a credential)."""
    try:
        # Redirects are not followed (httpx's default).
        response = httpx.post(url, json=payload, timeout=TIMEOUT_SECONDS)
        if response.status_code < 300:
            return True
        logger.warning("Alert webhook refused the alert", extra={"provider_status_code": response.status_code})
    except Exception as exc:  # noqa: BLE001
        logger.warning("Alert webhook unreachable", extra={"error_type": type(exc).__name__})
    return False


class _Storage:
    """What must survive a restart. Losing it is never fatal."""

    def __init__(self, directory: str | None) -> None:
        self.directory = Path(directory) if directory else None
        self._reported = False

    @property
    def marker(self) -> Path | None:
        return self.directory / "running" if self.directory else None

    def _problem(self, exc: Exception) -> None:
        if not self._reported:
            self._reported = True
            logger.warning("Alert state cannot be saved", extra={"error_type": type(exc).__name__})

    def load(self) -> dict:
        if self.directory:
            try:
                state = json.loads((self.directory / "alerts.json").read_text(encoding="utf-8"))
                if isinstance(state, dict):
                    return state
            except FileNotFoundError:
                pass
            except (OSError, ValueError) as exc:
                self._problem(exc)
        return {}

    def save(self, state: dict) -> None:
        if not self.directory:
            return
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            partial = self.directory / "alerts.json.tmp"
            with open(partial, "w", encoding="utf-8") as file:
                json.dump(state, file)
                file.flush()
                os.fsync(file.fileno())  # the machine may be about to die
            os.replace(partial, self.directory / "alerts.json")
        except OSError as exc:
            self._problem(exc)

    def mark_running(self) -> bool:
        """True when the previous run never said it was stopping."""
        if not self.marker:
            return False
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            unclean = self.marker.exists()
            self.marker.write_text("", encoding="utf-8")
            return unclean
        except OSError as exc:
            self._problem(exc)
            return False

    def mark_stopping(self) -> None:
        if self.marker:
            with suppress(OSError):
                self.marker.unlink(missing_ok=True)


class AlertMonitor:
    """One per process. ``deliver`` replaces sending (tests)."""

    def __init__(self, clock=time.time, deliver=None, state_dir: str | None = None) -> None:
        self._clock = clock
        self._deliver = deliver
        self._lock = threading.RLock()
        self._storage = _Storage(state_dir)
        self._events: dict[str, deque[float]] = {}
        self._streaks: dict[str, int] = {}
        # name -> last (time sent), repeats, muted, active
        self._sent: dict[str, dict] = {}
        self._unsent: list[dict] = []
        self._wake = threading.Event()
        self._sender: threading.Thread | None = None

    # --- Starting and stopping ---

    def start(self) -> None:
        """At application start-up: continue where the last run ended."""
        state = self._storage.load()
        try:
            sent = {
                name: {
                    "last": float(entry["last"]),
                    "repeats": min(max(int(entry["repeats"]), 0), 2),
                    "muted": int(entry["muted"]),
                    "active": bool(entry["active"]),
                }
                for name, entry in state.get("sent", {}).items()
                if name in CONDITIONS
            }
            unsent = [
                {
                    "payload": dict(item["payload"]),
                    "since": float(item["since"]),
                    "tries": int(item["tries"]),
                    "next": 0,
                }
                for item in state.get("unsent", [])
            ]
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            # A damaged file must not stop the application from starting.
            logger.warning("Saved alert state ignored", extra={"error_type": type(exc).__name__})
            sent, unsent = {}, []
        with self._lock:
            self._sent, self._unsent = sent, unsent[-MAX_UNSENT:]
        if self._unsent:
            self._start_sender()
        if self._storage.mark_running():
            self.raise_alert("unclean_restart")
            self._save()  # how many were held back, if this one was
        self._stop_marker_on_signal()

    def _stop_marker_on_signal(self) -> None:
        """A stop that was asked for is not a crash, even if a request
        keeps the server from finishing before it is killed. The handler
        only deletes a file: it must not take a lock."""

        def wrap(previous):
            def handler(number, frame):
                self._storage.mark_stopping()
                if callable(previous):
                    previous(number, frame)

            return handler

        if threading.current_thread() is not threading.main_thread():
            return
        for number in (signal.SIGINT, signal.SIGTERM):
            previous = signal.getsignal(number)
            if callable(previous):
                signal.signal(number, wrap(previous))

    def stop(self) -> None:
        self._storage.mark_stopping()

    # --- Reporting ---

    def record_response(self, status_code: int, detail: str | None = None) -> None:
        if status_code < 500 or status_code == 503:
            return
        self.failed("server_errors", detail=detail)

    def failed(self, name: str, detail: str | None = None) -> None:
        condition = CONDITIONS[name]
        now = self._clock()
        with self._lock:
            self._streaks[name] = streak = self._streaks.get(name, 0) + 1
            self._events.setdefault(name, deque(maxlen=1000)).append(now)
            count = self._recent(name, now)
        in_window = settings.ALERT_5XX_THRESHOLD if name == "server_errors" else condition.in_window
        if condition.in_a_row is not None and streak >= condition.in_a_row:
            self.raise_alert(name, count=max(count, streak), detail=detail)
        elif count >= in_window:
            self.raise_alert(name, count=count, detail=detail)

    def _recent(self, name: str, now: float) -> int:
        """Failures still inside the window. Called with the lock held."""
        events = self._events.get(name)
        while events and events[0] <= now - settings.ALERT_WINDOW_SECONDS:
            events.popleft()
        return len(events or ())

    def worked(self, name: str) -> None:
        if name not in self._streaks and name not in self._sent:
            return  # the usual case, without waiting for the lock
        with self._lock:
            self._streaks.pop(name, None)
            entry = self._sent.get(name)
            if not entry or not entry["active"] or self._recent(name, self._clock()):
                return
            entry["active"] = False
            entry["muted"] = 0
        logger.warning("ops_alert_resolved", extra={"condition": name})
        self._send(name, f"[RESOLVED] CareerOS: {name} has ended", 0)

    def raise_alert(self, condition: str, count: int = 1, detail: str | None = None) -> bool:
        """Log and send one alert, unless this condition is cooling down."""
        kind = CONDITIONS[condition]
        now = self._clock()
        with self._lock:
            entry = self._sent.setdefault(condition, {"last": None, "repeats": 0, "muted": 0, "active": False})
            muted = entry["muted"]
            if entry["last"] is not None:
                # A clock set back must not silence a condition.
                quiet = now - entry["last"] if now >= entry["last"] else float("inf")
                wait = settings.ALERT_COOLDOWN_SECONDS * 4 ** entry["repeats"]
                if quiet < wait:
                    entry["muted"] += 1
                    return False
                # Quiet for long enough afterwards: a new problem.
                entry["repeats"] = 0 if quiet >= 2 * wait and not muted else min(entry["repeats"] + 1, 2)
            entry |= {"last": now, "muted": 0, "active": True}
        text = f"[{kind.severity}] CareerOS: {kind.text}".format(count=count, window=settings.ALERT_WINDOW_SECONDS)
        if detail and _DETAIL.fullmatch(detail):
            text += f" ({detail})"
        else:
            detail = None
        if muted:
            text += f". {muted} more since the last message"
        text += f". First step: {kind.action}. Guide: {condition}"
        logger.error(
            "ops_alert", extra={"condition": condition, "count": count, "severity": kind.severity, "detail": detail}
        )
        self._send(condition, text, count)
        return True

    # --- Sending ---

    def _send(self, condition: str, text: str, count: int) -> None:
        when = datetime.fromtimestamp(self._clock(), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        payload = {
            "text": f"{text}. {when}",
            "condition": condition,
            "count": count,
            "machine": os.environ.get("FLY_MACHINE_ID"),
        }
        url = settings.ALERT_WEBHOOK_URL
        with self._lock:
            if url and self._deliver is None:
                self._unsent = [*self._unsent, {"payload": payload, "since": self._clock(), "tries": 0, "next": 0}]
                self._unsent = self._unsent[-MAX_UNSENT:]
                self._unsent[0]["next"] = 0  # something new: do not wait out a long pause
            self._save()
        if url and self._deliver is not None:
            self._deliver(url, payload)
        elif url:
            self._start_sender()

    def _save(self) -> None:
        self._storage.save({"sent": self._sent, "unsent": self._unsent})

    def _start_sender(self) -> None:
        with self._lock:
            self._wake.set()
            if self._sender is None or not self._sender.is_alive():
                sender = threading.Thread(target=self._send_all, name="ops-alert", daemon=True)
                try:
                    sender.start()
                except RuntimeError:  # no thread can be started: the next alert or restart sends it
                    logger.warning("Alert sender could not start")
                    return
                self._sender = sender

    def _send_all(self) -> None:
        """In order, until nothing is left: RESOLVED must never arrive
        before its alert. A refusal is about the channel, not about one
        message, so waiting with the first one holds nothing back."""
        while True:
            self._wake.clear()
            now = self._clock()
            with self._lock:
                kept = [item for item in self._unsent if now - item["since"] < GIVE_UP_SECONDS]
                if len(kept) < len(self._unsent):
                    logger.error("Alerts given up on", extra={"count": len(self._unsent) - len(kept)})
                    self._unsent = kept
                    self._save()
                if not self._unsent or not settings.ALERT_WEBHOOK_URL:
                    self._sender = None
                    return
                item = self._unsent[0]
            if item["next"] > now:
                self._wake.wait(min(item["next"] - now, 60))
                continue
            accepted = _post(settings.ALERT_WEBHOOK_URL, item["payload"])
            with self._lock:
                if accepted:
                    self._unsent = [other for other in self._unsent if other is not item]
                else:
                    pause = RETRY_SECONDS[min(item["tries"], len(RETRY_SECONDS) - 1)]
                    item["tries"] += 1
                    item["next"] = self._clock() + pause
                self._save()


monitor = AlertMonitor(state_dir=settings.ALERT_STATE_DIR)


# --- Classification -----------------------------------------------------------

# PostgreSQL error classes that mean "no connection", not "a bad query":
# 08 connection, 28 sign-in refused, 53 out of resources, 57P server stopping.
_UNREACHABLE = ("08", "28", "53", "57P")


def database_condition(exc: BaseException) -> str | None:
    """The condition a database error belongs to; None if it is not
    about reaching the database (a faulty query, for example)."""
    if isinstance(exc, PoolTimeoutError):
        return "server_busy"
    if isinstance(exc, OperationalError | InterfaceError):
        state = getattr(exc.orig, "sqlstate", None)
        if state == "57014":
            return "server_busy"
        if state is None or state.startswith(_UNREACHABLE):
            return "database_unreachable"
    return None
