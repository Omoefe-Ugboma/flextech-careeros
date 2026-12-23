"""Alerts reach the receiver, once, across failures and restarts, and
carry nothing private (Phase 5, workstream 5)."""

import asyncio
import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import openai
import pytest
import resend
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.core import alerts, ops_watch
from app.core.config import settings
from app.core.database import get_db
from app.core.logging_config import configure_logging
from app.core.request_context import RequestContextMiddleware
from app.integrations import openai_client
from app.main import app
from app.services import email
from app.services.processing.recovery import RecoveryWorker

from alert_receiver import receiver

BACKEND = Path(__file__).resolve().parents[1]
COOLDOWN = 900


class Clock:
    now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def desk(monkeypatch):
    """A monitor whose alerts are collected instead of sent."""
    monkeypatch.setattr(settings, "ALERT_WEBHOOK_URL", "https://hooks.example.com/x")
    clock, sent = Clock(), []
    monitor = alerts.AlertMonitor(clock=clock, deliver=lambda url, payload: sent.append(payload))
    monkeypatch.setattr(alerts, "monitor", monitor)
    return SimpleNamespace(
        monitor=monitor, clock=clock, sent=sent, names=lambda: [item["condition"] for item in sent],
        texts=lambda: [item["text"] for item in sent],
    )  # fmt: skip


@pytest.fixture
def channel(monkeypatch):
    with receiver() as state:
        monkeypatch.setattr(settings, "ALERT_WEBHOOK_URL", state.url)
        monkeypatch.setattr(alerts, "RETRY_SECONDS", (0.05,))
        yield state


# --- When an alert is raised ---------------------------------------------------


def test_repeats_come_further_apart_and_say_what_was_held_back(desk):
    times = []
    for _ in range(12 * 60):  # the same failure every minute for 12 hours
        before = len(desk.sent)
        desk.monitor.raise_alert("memory_low")
        if len(desk.sent) > before:
            times.append(round((desk.clock.now - 1_000_000) / 60))
        desk.clock.now += 60
    assert times == [0, 15, 75, 315, 555]  # 5 messages, not 720
    assert "14 more since the last message" in desk.texts()[1]


def test_a_new_problem_after_a_quiet_day_starts_again(desk):
    for _ in range(3):
        desk.monitor.raise_alert("memory_low")
        desk.clock.now += 86400
    desk.monitor.raise_alert("memory_low")
    desk.clock.now += COOLDOWN + 1
    assert desk.monitor.raise_alert("memory_low") is True


def test_a_complete_failure_on_a_quiet_site_is_noticed(desk):
    for _ in range(3):  # hours apart: never several in one window
        assert desk.sent == []
        desk.monitor.failed("ai_failing", detail="provider_timeout")
        desk.clock.now += 7200
    assert desk.names() == ["ai_failing"]
    assert "3 AI requests failed (provider_timeout)" in desk.texts()[0]


def test_a_partial_failure_on_a_busy_site_is_noticed(desk):
    for _ in range(5):
        assert desk.sent == []
        desk.monitor.failed("ai_failing")
        desk.monitor.worked("ai_failing")
        desk.clock.now += 10
    assert desk.names() == ["ai_failing"]
    # Not "resolved" while failures are still arriving.
    desk.monitor.worked("ai_failing")
    assert len(desk.sent) == 1


def test_the_end_is_told_once_and_only_after_an_alert(desk):
    desk.monitor.failed("ai_failing")
    desk.monitor.worked("ai_failing")
    assert desk.sent == []
    for _ in range(4):
        desk.monitor.failed("ai_failing")
    desk.clock.now += settings.ALERT_WINDOW_SECONDS + 1
    for _ in range(5):
        desk.monitor.worked("ai_failing")
    assert desk.names() == ["ai_failing", "ai_failing"]
    assert desk.texts()[1].startswith("[RESOLVED] CareerOS: ai_failing has ended")


def test_a_clock_set_back_does_not_silence_alerts(desk):
    desk.monitor.raise_alert("memory_low")
    desk.clock.now -= 10 * 86400
    assert desk.monitor.raise_alert("memory_low") is True


# --- What it says ---------------------------------------------------------------


@pytest.mark.parametrize("name", alerts.CONDITIONS)
def test_every_alert_names_its_severity_first_step_and_guide_entry(desk, name):
    desk.monitor.raise_alert(name, count=7)
    [message] = desk.sent
    kind = alerts.CONDITIONS[name]
    assert message["text"].startswith(f"[{kind.severity}] CareerOS: ")
    assert f"First step: {kind.action}" in message["text"] and f"Guide: {name}" in message["text"]
    assert "{" not in message["text"]
    assert set(message) == {"text", "condition", "count", "machine"}


def test_the_guide_explains_every_alert():
    guide = BACKEND.parent / "docs" / "operations" / "monitoring-and-incident-response.md"
    text = guide.read_text(encoding="utf-8")
    assert [name for name in alerts.CONDITIONS if f"`{name}`" not in text] == []


@pytest.mark.parametrize(
    "detail",
    ["ann@example.com", "Bearer abc", "password is hunter2", "<https://evil.example|click>", "x" * 101, "a\nb"],
)
def test_a_detail_that_is_not_a_plain_code_is_dropped(desk, detail, log_capture):
    desk.monitor.raise_alert("server_error", detail=detail)
    assert detail not in desk.texts()[0]
    assert detail not in log_capture.text


# --- Delivery -------------------------------------------------------------------


def test_a_refused_alert_is_retried_until_accepted(channel):
    channel.answers = [500, 429, 404]
    alerts.AlertMonitor().raise_alert("memory_low")
    assert channel.wait(1) == ["memory_low"]
    time.sleep(0.2)
    assert channel.tried == 4 and len(channel.got) == 1


def test_messages_arrive_in_order_after_an_outage(channel, monkeypatch):
    """Found in the container drill: RESOLVED overtook its own alert."""
    monkeypatch.setattr(alerts, "RETRY_SECONDS", (0.3,))
    channel.answers = [500, 500]
    monitor = alerts.AlertMonitor()
    monitor.raise_alert("memory_low")
    monitor.worked("memory_low")
    monitor.raise_alert("storage_low")
    assert channel.wait(3) == ["memory_low", "memory_low", "storage_low"]
    assert "[CRITICAL]" in channel.got[0]["text"] and "[RESOLVED]" in channel.got[1]["text"]


def test_a_new_alert_does_not_wait_out_a_long_pause(channel, monkeypatch):
    monkeypatch.setattr(alerts, "RETRY_SECONDS", (900,))
    channel.answers = [500]
    monitor = alerts.AlertMonitor()
    monitor.raise_alert("memory_low")
    end = time.time() + 20
    while not (monitor._unsent and monitor._unsent[0]["tries"]) and time.time() < end:
        time.sleep(0.02)
    monitor.raise_alert("storage_low")
    assert channel.wait(2) == ["memory_low", "storage_low"]


def test_an_unsent_alert_survives_a_restart_and_is_not_repeated(channel, monkeypatch, tmp_path):
    with monkeypatch.context() as down:
        down.setattr(alerts.AlertMonitor, "_start_sender", lambda self: None)  # dies before it can send
        first = alerts.AlertMonitor(state_dir=str(tmp_path))
        first.start()
        first.raise_alert("memory_low")
    # The process is gone; a new one starts.
    second = alerts.AlertMonitor(state_dir=str(tmp_path))
    second.start()
    assert sorted(channel.wait(2)) == ["memory_low", "unclean_restart"]
    assert second.raise_alert("memory_low") is False  # still cooling down
    end = time.time() + 5
    while second._sender is not None and time.time() < end:  # it saves, then ends
        time.sleep(0.02)
    assert json.loads((tmp_path / "alerts.json").read_text())["unsent"] == []


def test_an_alert_is_given_up_after_a_day(monkeypatch, caplog):
    monkeypatch.setattr(settings, "ALERT_WEBHOOK_URL", "https://hooks.example.com/x")
    monkeypatch.setattr(alerts, "_post", lambda url, payload: False)
    clock = Clock()
    monitor = alerts.AlertMonitor(clock=clock)
    monitor._unsent = [{"payload": {}, "since": clock.now - alerts.GIVE_UP_SECONDS, "tries": 90, "next": 0}]
    monitor._send_all()
    assert monitor._unsent == [] and "Alerts given up on" in caplog.text


@pytest.mark.parametrize(
    "content",
    ["", "[]", "{", '{"sent": {"memory_low": {"last": "x"}}}', '{"sent": [], "unsent": 3}', '{"unsent": [{}]}'],
)
def test_a_damaged_state_file_never_stops_the_start(tmp_path, content):
    (tmp_path / "alerts.json").write_text(content, encoding="utf-8")
    monitor = alerts.AlertMonitor(state_dir=str(tmp_path))
    monitor.start()
    assert monitor.raise_alert("memory_low") is True


def test_a_place_that_cannot_be_written_is_reported_once(tmp_path, caplog):
    (tmp_path / "file").write_text("")
    monitor = alerts.AlertMonitor(state_dir=str(tmp_path / "file" / "ops"))
    monitor.start()
    assert monitor.raise_alert("memory_low") and monitor.raise_alert("storage_low")
    assert caplog.text.count("Alert state cannot be saved") == 1


def test_the_address_is_never_logged_even_when_it_works(channel, capsys):
    """httpx logs every URL it calls at INFO: with the real logging this
    wrote the webhook's secret into the logs."""
    configure_logging("DEBUG", "json")
    try:
        assert alerts._post(channel.url, {"condition": "x"}) is True
    finally:
        configure_logging(settings.LOG_LEVEL, settings.LOG_FORMAT)
    assert "SECRET-PART" not in capsys.readouterr().err


def test_the_test_alert_reports_honestly(channel, capsys, monkeypatch):
    from scripts import send_test_alert

    assert send_test_alert.main() == 0
    assert channel.got[0]["condition"] == "test"
    channel.answers = [403]
    assert send_test_alert.main() == 1
    monkeypatch.setattr(settings, "ALERT_WEBHOOK_URL", None)
    assert send_test_alert.main() == 2
    assert "SECRET-PART" not in capsys.readouterr().out


@pytest.mark.parametrize("env", ["production", "development"])
def test_a_plain_http_receiver_is_only_for_tests(env):
    from app.core.config import Settings

    values = dict(_env_file=None, DATABASE_URL="sqlite://", JWT_SECRET_KEY="k" * 48, COOKIE_SECURE=True)
    with pytest.raises(ValueError, match="ALERT_WEBHOOK_URL"):
        Settings(**values, APP_ENV=env, ALERT_WEBHOOK_URL="http://127.0.0.1:9/x")
    assert Settings(**values, APP_ENV="test", ALERT_WEBHOOK_URL="http://127.0.0.1:9/x")


# --- Requests ---------------------------------------------------------------------


def lost_connection(state=None):
    original = Exception("connection to 10.0.0.1 failed for user bob")
    original.sqlstate = state
    return OperationalError("SELECT 1", {}, original)


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (lost_connection(), "database_unreachable"),
        (lost_connection("08006"), "database_unreachable"),
        (lost_connection("28P01"), "database_unreachable"),
        (lost_connection("53300"), "database_unreachable"),
        (lost_connection("57P01"), "database_unreachable"),
        (lost_connection("57014"), "server_busy"),
        (PoolTimeoutError("QueuePool limit"), "server_busy"),
        (lost_connection("40P01"), None),
        (ProgrammingError("SELECT", {}, Exception()), None),
        (ValueError(), None),
    ],
)
def test_database_errors_are_told_apart(exc, expected):
    assert alerts.database_condition(exc) == expected


def test_a_failing_database_is_named_instead_of_server_errors(desk, monkeypatch):
    def broken():
        raise lost_connection()
        yield

    monkeypatch.setitem(app.dependency_overrides, get_db, broken)
    client = TestClient(app, raise_server_exceptions=False)
    for _ in range(6):
        assert client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "x"}).status_code == 500
    assert desk.names() == ["database_unreachable"]
    assert "bob" not in str(desk.sent) and "10.0.0.1" not in str(desk.sent)


def test_one_unexpected_error_is_reported_with_its_route_and_no_data(desk, client, authenticated_client, monkeypatch):
    _, headers = authenticated_client()

    def broken(*args, **kwargs):
        raise RuntimeError("secret detail about ann@example.com")

    monkeypatch.setattr("sqlalchemy.orm.Session.scalar", broken)
    fragile = TestClient(app, raise_server_exceptions=False)
    fragile.app = app
    response = fragile.get("/api/v1/jobs/98765", headers={**headers, "X-Request-ID": "visit-evil.example"})
    assert response.status_code == 500
    assert desk.names() == ["server_error"]
    text = desk.texts()[0]
    assert not re.search("98765|ann@|secret|evil|RuntimeError", text)


def run(inner):
    """One request through the real middleware around ``inner``."""
    messages = []

    async def send(message):
        messages.append(message)

    async def receive():
        await asyncio.Event().wait()  # the visitor stays connected and silent

    scope = {"type": "http", "method": "GET", "path": "/x", "headers": []}
    asyncio.run(RequestContextMiddleware(inner)(scope, receive, send))


def test_a_download_that_breaks_half_way_counts_as_an_error(desk):
    async def inner(scope, receive, send):
        def chunks():
            yield b"start"
            raise RuntimeError("disk gone")

        await StreamingResponse(chunks())(scope, receive, send)

    with pytest.raises(Exception):  # noqa: B017 (an ExceptionGroup or the error itself)
        run(inner)
    assert desk.names() == ["server_error"]


def test_requests_cancelled_by_a_stop_are_not_errors(desk):
    async def inner(scope, receive, send):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        run(inner)
    assert desk.sent == []


# --- Providers ----------------------------------------------------------------------


def provider_error(kind, status, code=None):
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    body = {"code": code, "message": "about the CV of Ann Example"}
    return kind("about the CV of Ann Example", response=httpx.Response(status, request=request), body=body)


@pytest.mark.parametrize(
    ("make", "attempts", "expected"),
    [
        (lambda: provider_error(openai.AuthenticationError, 401), 1, ["ai_refused"]),
        (lambda: provider_error(openai.RateLimitError, 429, "insufficient_quota"), 1, ["ai_refused"]),
        (lambda: provider_error(openai.InternalServerError, 500), 2, []),
        (lambda: provider_error(openai.InternalServerError, 500), 3, ["ai_failing"]),
        (lambda: openai.APIConnectionError(request=httpx.Request("POST", "https://x.example")), 3, ["ai_failing"]),
        (lambda: openai_client.AIBusyError(), 20, []),
        (lambda: openai_client.AIInputTooLargeError("OPENAI_MAX_CV_CHARS"), 20, []),
    ],
)
def test_ai_failures(desk, make, attempts, expected):
    def fail(timeout):
        raise make()

    for _ in range(attempts):
        with pytest.raises(Exception):  # noqa: B017 (each kind)
            openai_client.call_with_deadline(fail, operation="cv_extraction", model="gpt-6-luna", max_retries=0)
    assert desk.names() == expected
    assert "Ann Example" not in str(desk.sent)


def test_ai_working_again_is_told(desk):
    openai_client._report_attempt("provider_auth_failed")
    openai_client._report_attempt("success")
    assert [text.split()[0] for text in desk.texts()] == ["[WARNING]", "[RESOLVED]"]


@pytest.mark.parametrize(
    ("exc", "sends", "expected"),
    [
        (resend.exceptions.InvalidApiKeyError("bad key re_SECRET", "invalid_api_key", 403), 1, ["email_refused"]),
        (resend.exceptions.RateLimitError("quota", "daily_quota_exceeded", 429), 1, ["email_refused"]),
        (ConnectionError("cannot reach ann@example.com"), 2, []),
        (ConnectionError("cannot reach ann@example.com"), 3, ["email_failing"]),
    ],
)
def test_email_failures(desk, monkeypatch, exc, sends, expected):
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_test")

    def send(params, options=None):
        raise exc

    monkeypatch.setattr(email.resend.Emails, "send", send)
    for _ in range(sends):
        with pytest.raises(email.EmailDeliveryError):
            email.send_email("ann@example.com", "Subject", "<p>token</p>")
    assert desk.names() == expected
    assert "ann@" not in str(desk.sent) and "SECRET" not in str(desk.sent)

    monkeypatch.setattr(email.resend.Emails, "send", lambda params, options=None: None)
    desk.clock.now += settings.ALERT_WINDOW_SECONDS + 1
    email.send_email("ann@example.com", "Subject", "<p>token</p>")
    assert len(desk.sent) == 2 * len(expected)


# --- Background work and resources ------------------------------------------------------


def run_worker(passes):
    remaining = iter(passes)
    done = threading.Event()

    def run_pass(stop_event):
        step = next(remaining, None)
        if step is None:
            done.set()
            return None
        if isinstance(step, Exception):
            raise step
        return step

    worker = RecoveryWorker(interval_seconds=0.001, run_pass=run_pass, name="processing-recovery")
    worker.start()
    assert done.wait(10)
    worker.stop(5)


def test_a_database_outage_is_noticed_without_any_visitor(desk):
    run_worker([lost_connection()] * 4)
    assert desk.names() == ["database_unreachable"]
    desk.clock.now += settings.ALERT_WINDOW_SECONDS + 1
    run_worker([None])
    assert desk.texts()[1].startswith("[RESOLVED]")


def test_failing_background_work_is_noticed(desk):
    run_worker([ValueError("x")] * 2)
    assert desk.sent == []
    desk.clock.now += settings.ALERT_WINDOW_SECONDS + 1
    run_worker([SimpleNamespace(errors=1)] * 3)  # the pass ends, but records in it fail
    assert desk.names() == ["background_work_failing"]


def test_a_background_thread_that_died_is_noticed(desk):
    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join()
    ops_watch.OpsWatch(workers=[SimpleNamespace(thread=dead)]).look()
    assert desk.names() == ["background_work_failing"]


def files(root, **contents):
    for name, text in contents.items():
        path = root / name.replace("__", "/").replace("~", ".")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return str(root)


def test_free_memory_is_the_nearest_limit(tmp_path):
    mb = 1024 * 1024
    assert ops_watch.free_memory_mb(str(tmp_path)) is None
    root = files(tmp_path, proc__meminfo="MemTotal: 483328 kB\nMemAvailable: 270336 kB\n")
    assert ops_watch.free_memory_mb(root) == 264
    group = tmp_path / "sys/fs/cgroup"
    group.mkdir(parents=True)
    (group / "memory.max").write_text("max")
    (group / "memory.current").write_text(str(300 * mb))
    assert ops_watch.free_memory_mb(root) == 264  # no container limit
    (group / "memory.max").write_text(str(400 * mb))
    (group / "memory.stat").write_text(f"anon 1\nfile {50 * mb}\nshmem {10 * mb}\n")
    assert ops_watch.free_memory_mb(root) == 140


def test_low_memory_alerts_and_resolves_with_a_margin(desk, monkeypatch):
    monkeypatch.setattr(settings, "ALERT_MIN_FREE_MEMORY_MB", 64)
    free = [200]
    monkeypatch.setattr(ops_watch, "free_memory_mb", lambda: free[0])
    watch = ops_watch.OpsWatch()
    for free[0] in (200, 64, 63, 20, 70, 95):  # noqa: B020
        watch.look()
    assert desk.names() == ["memory_low"] and "63MB-free" in desk.texts()[0]
    free[0] = 96
    watch.look()
    assert desk.texts()[1].startswith("[RESOLVED]")


def test_busy_workers_alert_only_when_it_lasts(desk):
    waiting = [1]
    limiter = SimpleNamespace(statistics=lambda: SimpleNamespace(tasks_waiting=waiting[0]))
    watch = ops_watch.OpsWatch(limiter=limiter)
    for _ in range(4):
        watch.look()
    waiting[0] = 0
    watch.look()
    assert desk.sent == []
    waiting[0] = 3
    for _ in range(5):
        watch.look()
    assert desk.names() == ["workers_exhausted"]


def test_a_full_volume_is_noticed(desk, monkeypatch):
    monkeypatch.setattr(settings, "ALERT_MIN_FREE_STORAGE_PERCENT", 10)
    monkeypatch.setattr(ops_watch.shutil, "disk_usage", lambda path: SimpleNamespace(total=1000, free=99))
    ops_watch.OpsWatch().look()
    assert desk.names() == ["storage_low"]


# --- A real server ----------------------------------------------------------------------------


@pytest.fixture
def server(tmp_path, channel):
    """The real application as its own process, killed and started again."""
    running = []
    env = {
        **{name: os.environ[name] for name in ("SYSTEMROOT", "PATH", "HOME", "USERPROFILE") if name in os.environ},
        "APP_ENV": "test", "CAREEROS_IGNORE_ENV_FILE": "1", "JWT_SECRET_KEY": "k" * 48, "PYTHONPATH": str(BACKEND),
        # Nothing listens there: the database is unreachable from the start.
        "DATABASE_URL": "postgresql+psycopg://u:db-secret-value@127.0.0.1:9/x_test?connect_timeout=2",
        "ALERT_WEBHOOK_URL": channel.url, "PROCESSING_RECOVERY_INTERVAL_SECONDS": "1",
        "ALERT_MIN_FREE_MEMORY_MB": "0", "ALERT_MIN_FREE_STORAGE_PERCENT": "0",
    }  # fmt: skip

    def start(**more):
        log = open(tmp_path / f"log{len(running)}", "wb")
        code = "import uvicorn; from app.main import app; uvicorn.run(app, host='127.0.0.1', port=0, log_config=None)"
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {}
        process = subprocess.Popen(
            [sys.executable, "-c", code], cwd=tmp_path, env=env | more, stdout=log, stderr=log, **flags
        )
        running.append(process)
        # Its own log, not the marker: a killed run leaves that behind.
        end = time.time() + 120
        while "Application startup complete" not in Path(log.name).read_text():
            assert process.poll() is None and time.time() < end, Path(log.name).read_text()[-2000:]
            time.sleep(0.05)
        return process

    yield SimpleNamespace(start=start, logs=lambda: "".join(p.read_text() for p in tmp_path.glob("log*")))
    for process in running:
        process.kill()
        process.wait(10)


def test_a_crash_and_an_outage_are_told_once_across_restarts(server, channel, tmp_path):
    process = server.start()
    assert channel.wait(1) == ["database_unreachable"]
    time.sleep(0.3)  # let the acceptance be saved
    process.kill()  # as the kernel does when memory runs out
    process.wait(10)

    process = server.start()
    assert channel.wait(2) == ["database_unreachable", "unclean_restart"]
    time.sleep(3)  # the database is still down, and still cooling down
    assert len(channel.got) == 2

    process.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGTERM)
    process.wait(30)
    if sys.platform != "win32":  # Windows has no comparable polite stop
        assert not (tmp_path / "storage/ops/running").exists()
        server.start()
        time.sleep(3)
        assert len(channel.got) == 2, "a normal stop was reported as a crash"
    sent, logs = json.dumps(channel.got), server.logs()
    for secret in ("db-secret-value", "SECRET-PART", "k" * 48):
        assert secret not in sent and secret not in logs
