"""Rate limits under real concurrency and across restarts, on PostgreSQL
(Phase 5). The server tests start the real application process and send
raw HTTP, because a client library would tidy up forged headers. They
show what the application does with a header, not what Fly's proxy does.
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import func, select
from starlette.requests import Request

from app.api.auth import login
from app.core.config import settings
from app.models.rate_limit_event import RateLimitEvent
from app.models.user import User
from app.schemas.auth import UserLogin
from app.services.auth import rate_limits

from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_engine,
)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

BACKEND = Path(__file__).resolve().parents[1]
FORGOT = "/api/v1/auth/forgot-password"


def at_once(count, action):
    barrier = threading.Barrier(count)

    def run(n):
        barrier.wait(60)
        return action(n)

    with ThreadPoolExecutor(count) as pool:
        return list(pool.map(run, range(count)))


def test_simultaneous_requests_cannot_pass_a_limit(pg):
    def attempt(n):
        with pg() as db:
            try:
                # The shared limits in either order: no deadlock.
                limits = [
                    rate_limits.Limit("visitor", f"v{n % 2}", 4, timedelta(hours=1)),
                    rate_limits.Limit("day", "all", 6),
                ]
                rate_limits.take(db, limits if n % 3 else limits[::-1])
                return "taken"
            except rate_limits.RateLimited:
                return "refused"

    results = at_once(15, attempt)
    assert results.count("taken") == 6
    with pg() as db:
        rows = dict(db.execute(select(RateLimitEvent.scope, func.count()).group_by(RateLimitEvent.scope)).all())
    assert rows == {"visitor": 6, "day": 6}


def test_simultaneous_password_guesses_from_one_address_cannot_pass_the_limit(pg, monkeypatch):
    """One guess for each of 12 accounts, all at once, with a limit of 5."""
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "Fly-Client-IP")
    monkeypatch.setattr(settings, "LOGIN_MAX_CLIENT_FAILURES", 5)
    request = Request({"type": "http", "headers": [(b"fly-client-ip", b"203.0.113.5")]})

    def guess(n):
        with pg() as db:
            try:
                login(UserLogin(email=f"guess{n}@example.com", password="wrong-password-1"), request, Response(), db)
            except HTTPException as refused:
                return refused.status_code

    results = at_once(12, guess)
    assert results.count(401) == 5 and results.count(429) == 7


def test_a_distributed_burst_of_registrations_stops_at_the_daily_share(pg, monkeypatch):
    monkeypatch.setattr(settings, "VERIFICATION_EMAILS_PER_DAY", 7)

    def register(n):
        with pg() as db:
            try:
                rate_limits.take_registration(db, f"198.51.100.{n}")
                return 201
            except HTTPException as refused:
                return refused.status_code

    results = at_once(15, register)
    assert results.count(201) == 7 and results.count(429) == 8


# --- The real server ---------------------------------------------------------------------------


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Server:
    """The application as the image starts it, on a local port."""

    def __init__(self):
        self.port = free_port()
        env = {
            **os.environ,
            "APP_ENV": "test",
            "CAREEROS_IGNORE_ENV_FILE": "1",
            "DATABASE_URL": TEST_DATABASE_URL,
            "JWT_SECRET_KEY": "synthetic-signing-key-for-restart-tests-000000",
            "RESEND_API_KEY": "",
            "OPENAI_API_KEY": "",
            "PROCESSING_RECOVERY_ENABLED": "false",
            "CLIENT_IP_HEADER": "Fly-Client-IP",
            "EMAIL_REQUEST_MAX_PER_CLIENT": "3",
            "PYTHONPATH": str(BACKEND),
            # The image passes --forwarded-allow-ips "*"; Windows would expand the star.
            "FORWARDED_ALLOW_IPS": "*",
        }
        command = [sys.executable, "-m", "uvicorn", "app.serve:app", "--host", "127.0.0.1", "--port", str(self.port)]
        command += ["--proxy-headers", "--no-access-log"]
        self.process = subprocess.Popen(
            command, cwd=BACKEND, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

    def __enter__(self):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            assert self.process.poll() is None, "the server stopped"
            try:
                if self.send("GET", "/health", []) == 200:
                    return self
            except OSError:
                time.sleep(0.2)
        raise AssertionError("the server did not start")

    def __exit__(self, *_):
        self.process.kill()  # a crash, not a tidy stop
        self.process.wait(30)

    def send(self, method, path, headers, body=None) -> int:
        payload = json.dumps(body).encode() if body is not None else b""
        lines = [f"{method} {path} HTTP/1.1", "Host: localhost", "Connection: close", "Content-Type: application/json"]
        lines += [f"Content-Length: {len(payload)}", *headers]
        with socket.create_connection(("127.0.0.1", self.port), timeout=30) as connection:
            connection.sendall("\r\n".join(lines).encode("latin-1") + b"\r\n\r\n" + payload)
            answer = b""
            while chunk := connection.recv(65536):
                answer += chunk
        return int(answer.split(b" ", 2)[1])

    def ask(self, *headers) -> int:
        return self.send("POST", FORGOT, list(headers), {"email": "nobody@example.com"})


def test_limits_survive_a_crash_and_are_shared_by_processes(pg):
    visitor = "Fly-Client-IP: 203.0.113.5"
    with Server() as first, Server() as second:
        assert [first.ask(visitor), second.ask(visitor), first.ask(visitor)] == [200, 200, 200]
        assert first.ask(visitor) == second.ask(visitor) == 429
    with Server() as restarted:
        assert restarted.ask(visitor) == 429
        assert restarted.ask("Fly-Client-IP: 198.51.100.7") == 200


def test_the_running_server_refuses_forged_and_malformed_headers(pg):
    real = "Fly-Client-IP: 203.0.113.5"
    with Server() as server:
        for headers in (
            [],
            ["X-Forwarded-For: 203.0.113.5"],
            ["Fly-Client-IP: 198.51.100.7", real],
            [real, "FLY-CLIENT-IP: 203.0.113.5"],
            ["Fly-Client-IP: 198.51.100.7,203.0.113.5"],
            ["Fly-Client-IP: 127.0.0.1"],
            ["Fly-Client-IP:"],
        ):
            assert server.ask(*headers) == 400, headers
        # uvicorn trusts X-Forwarded-For for its own use; the limits do not.
        codes = [server.ask(f"X-Forwarded-For: 198.51.100.{n}", real) for n in range(4)]
        assert codes == [200, 200, 200, 429]
        with pg() as db:
            assert db.scalar(select(func.count()).select_from(RateLimitEvent)) == 3
            assert db.scalar(select(func.count()).select_from(User)) == 0
