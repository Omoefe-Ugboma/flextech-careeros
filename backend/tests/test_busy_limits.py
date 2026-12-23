"""Staying up under load (Phase 5, workstream 4): password work is
queued, a stopped statement is a clear "busy", and health checks need no
worker thread. docs/phase-5/04-memory-timeouts-and-performance.md"""

import inspect
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.errors import AppError
from app.main import app, health_check
from app.models.user import User
from app.services.auth import password

GOOD_PASSWORD = "Synthetic-pass-9184"


@pytest.fixture
def slow_hash(monkeypatch):
    """Replaces Argon2 with a short wait that records how many overlap."""
    seen = SimpleNamespace(now=0, most=0, total=0)
    lock = threading.Lock()

    def work(*args):
        with lock:
            seen.now += 1
            seen.total += 1
            seen.most = max(seen.most, seen.now)
        time.sleep(0.02)
        with lock:
            seen.now -= 1
        return "hashed"

    monkeypatch.setattr(password, "password_hash", SimpleNamespace(hash=work, verify=work))
    return seen


@pytest.fixture
def no_turn(monkeypatch):
    monkeypatch.setattr(password.turns, "take", lambda: False)


# --- The queue ----------------------------------------------------------------


@pytest.mark.parametrize("allowed", [1, 2])
def test_only_the_allowed_number_run_at_once_and_everyone_is_served(slow_hash, monkeypatch, allowed):
    monkeypatch.setattr(settings, "PASSWORD_HASH_MAX_CONCURRENT", allowed)
    with ThreadPoolExecutor(12) as pool:
        results = list(
            pool.map(lambda n: password.hash_password("x") if n % 2 else password.verify_password("x", "y"), range(12))
        )
    assert results == ["hashed"] * 12
    assert slow_hash.most == allowed
    assert (password.turns.running, password.turns.waiting) == (0, 0)


def test_a_full_queue_and_a_long_wait_are_refused(slow_hash, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD_HASH_WAIT_SECONDS", 0.05)
    outcomes = []

    def other():
        try:
            password.hash_password("x")
        except AppError as exc:
            outcomes.append((exc.status_code, exc.code, exc.headers))

    with password.password_slot():
        thread = threading.Thread(target=other)
        thread.start()
        thread.join(5)  # waited, then gave up
        monkeypatch.setattr(settings, "PASSWORD_HASH_WAIT_SECONDS", 60)
        monkeypatch.setattr(settings, "PASSWORD_HASH_MAX_WAITING", 0)
        thread = threading.Thread(target=other)
        thread.start()
        thread.join(5)  # refused at once
        assert not thread.is_alive()
    assert outcomes == [(503, "server_busy", {"Retry-After": "5"})] * 2
    assert slow_hash.total == 0
    assert (password.turns.running, password.turns.waiting) == (0, 0)


def test_a_turn_is_given_back_after_an_error_and_can_be_nested(slow_hash):
    with pytest.raises(ValueError):
        with password.password_slot():
            password.hash_password("x")  # no deadlock with its own turn
            raise ValueError
    assert password.turns.running == 0
    assert password.hash_password("x") == "hashed"


# --- The endpoints -------------------------------------------------------------


def counts(db):
    return {t.name: db.scalar(select(func.count()).select_from(t)) for t in Base.metadata.sorted_tables}


ENDPOINTS = {
    "login": ("/api/v1/auth/login", {"email": "a@example.com", "password": GOOD_PASSWORD}),
    "register": (
        "/api/v1/auth/register",
        {"full_name": "Ann Example", "email": "new@example.com", "password": GOOD_PASSWORD},
    ),
    "register_company": (
        "/api/v1/auth/register/company",
        {
            "company_name": "Example Ltd",
            "company_email": "hr@example.com",
            "contact_phone": "+44 20 7946 0000",
            "admin_full_name": "Ann Example",
            "admin_email": "admin@example.com",
            "password": GOOD_PASSWORD,
        },
    ),
    "reset": ("/api/v1/auth/reset-password", {"token": "t" * 43, "new_password": GOOD_PASSWORD}),
    "change": ("/api/v1/auth/change-password", {"current_password": "old", "new_password": GOOD_PASSWORD}),
    "invitation": (
        "/api/v1/invitations/accept-new",
        {"token": "t" * 43, "full_name": "Ann Example", "password": GOOD_PASSWORD},
    ),
    "deletion": ("/api/v1/account/deletion", {"password": "x", "confirmation": "DELETE MY ACCOUNT"}),
}


@pytest.mark.parametrize("name", ENDPOINTS)
def test_a_busy_refusal_counts_and_changes_nothing(name, client, test_db, authenticated_client, no_turn):
    """No attempt is counted, no share of the daily emails used, no lock
    taken: the turn comes before everything else."""
    _, headers = authenticated_client()
    before = counts(test_db)
    path, body = ENDPOINTS[name]
    response = client.post(path, json=body, headers=headers)
    assert (response.status_code, response.json()["code"]) == (503, "server_busy"), response.text
    assert response.headers["Retry-After"] == "5"
    ignore = {"rate_limit_events"} if name in ("reset", "invitation") else set()  # the link limit runs first
    after = counts(test_db)
    assert {k: v for k, v in after.items() if k not in ignore} == {k: v for k, v in before.items() if k not in ignore}


def test_every_function_that_hashes_is_reached_through_a_turn():
    """The two primitives take a turn themselves, and nothing else in the
    application uses the hasher directly."""
    from pathlib import Path

    root = Path(password.__file__).parents[2]
    direct = [p.name for p in root.rglob("*.py") if "password_hash." in p.read_text(encoding="utf-8")]
    assert direct == ["password.py"]
    for function in (password.hash_password, password.verify_password):
        assert "with password_slot():" in inspect.getsource(function)


@pytest.mark.parametrize("name", ["change", "deletion"])
def test_no_connection_is_held_while_waiting_for_a_turn(name, client, test_db, authenticated_client, monkeypatch):
    _, headers = authenticated_client()
    open_transactions = []
    monkeypatch.setattr(password.turns, "take", lambda: open_transactions.append(test_db.in_transaction()))
    path, body = ENDPOINTS[name]
    assert client.post(path, json=body, headers=headers).status_code == 503
    assert open_transactions == [False]


def test_no_connection_is_held_while_waiting_for_an_ai_slot(client, test_db, authenticated_client, monkeypatch):
    """Measured: a draft request held one for 9.7 seconds, doing nothing."""
    from app.services.job_application import generation

    _, headers = authenticated_client()
    open_transactions = []

    def waiting():
        open_transactions.append(test_db.in_transaction())
        raise AppError("busy", status_code=503, code="ai_busy")
        yield

    monkeypatch.setattr(generation, "_ai_slot_or_busy", contextmanager(waiting))

    response = client.post("/api/v1/job-applications/1/generate", json={"content_version": 0}, headers=headers)
    assert response.json()["code"] == "ai_busy", response.text
    assert open_transactions == [False]


# --- Database limits ------------------------------------------------------------


def database_error(sqlstate):
    original = Exception("details that must not be shown")
    original.sqlstate = sqlstate
    return OperationalError("SELECT secret", {}, original)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (database_error("57014"), (503, "server_busy")),
        (PoolTimeoutError("QueuePool limit"), (503, "server_busy")),
        (database_error("08006"), (500, "internal_error")),  # a lost connection stays an ordinary error
    ],
)
def test_database_limits_become_a_clear_busy_answer(error, expected, log_capture):
    def broken():
        raise error
        yield

    app.dependency_overrides[get_db] = broken
    try:
        response = TestClient(app, raise_server_exceptions=False).post(
            "/api/v1/auth/refresh", cookies={"refresh_token": "x"}
        )
        if response.status_code == 401:  # no cookie read before the database: use another route
            pytest.fail("the route did not reach the database")
    finally:
        app.dependency_overrides.clear()
    assert (response.status_code, response.json()["code"]) == expected
    assert "secret" not in response.text and "QueuePool" not in response.text


def test_the_time_limit_is_on_by_default():
    assert type(settings).model_fields["DB_STATEMENT_TIMEOUT_MS"].default == 15000


# --- Worker threads --------------------------------------------------------------


def test_the_health_check_needs_no_worker_thread():
    """As a plain function it would wait for a free thread, and the
    platform restarts a machine whose check does not answer."""
    assert inspect.iscoroutinefunction(health_check)


# --- Memory, for real ------------------------------------------------------------

TEN_AT_ONCE = """
import resource
from concurrent.futures import ThreadPoolExecutor
from app.services.auth.password import hash_password, verify_password
known = hash_password("Synthetic-pass-9184")
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
with ThreadPoolExecutor(10) as pool:
    assert all(pool.map(lambda _: verify_password("Synthetic-pass-9184", known), range(20)))
print((resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before) // 1024)
"""


@pytest.mark.skipif(sys.platform != "linux", reason="needs Linux memory accounting; runs in CI and in the image")
def test_ten_simultaneous_checks_need_the_memory_of_one():
    done = subprocess.run([sys.executable, "-c", TEN_AT_ONCE], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert int(done.stdout) < 40  # MB more than one check; without the queue, about 576


def test_users_survive_a_burst_with_real_hashing(client, test_db):
    """The real Argon2 through the queue still accepts the right password
    and refuses the wrong one."""
    hashed = password.hash_password(GOOD_PASSWORD)
    test_db.add(User(email="burst@example.com", hashed_password=hashed, is_active=True, is_verified=True))
    test_db.commit()

    def login(word):
        return client.post("/api/v1/auth/login", json={"email": "burst@example.com", "password": word}).status_code

    assert [login(GOOD_PASSWORD), login("wrong-password-1"), login(GOOD_PASSWORD)] == [200, 401, 200]
