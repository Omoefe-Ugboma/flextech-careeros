"""Operational alerts: threshold, window, cooldown, content, isolation."""

import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import alerts
from app.core.config import settings
from app.core.database import get_db
from app.main import app

URL = "https://hooks.example.com/services/SECRET-PART"


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(settings, "ALERT_WEBHOOK_URL", URL)
    monkeypatch.setattr(settings, "ALERT_5XX_THRESHOLD", 3)
    monkeypatch.setattr(settings, "ALERT_WINDOW_SECONDS", 60)
    monkeypatch.setattr(settings, "ALERT_COOLDOWN_SECONDS", 600)
    clock, sent = Clock(), []
    return alerts.AlertMonitor(clock=clock, deliver=lambda url, payload: sent.append(payload)), clock, sent


def test_alerts_at_the_threshold_once_per_cooldown(setup):
    monitor, clock, sent = setup
    monitor.record_response(500)
    monitor.record_response(500)
    assert sent == []
    for _ in range(5):
        monitor.record_response(500)
    assert [p["condition"] for p in sent] == ["server_errors"]
    clock.now += 601
    for _ in range(3):
        monitor.record_response(502)
    assert len(sent) == 2


def test_slow_errors_and_expected_answers_do_not_alert(setup):
    monitor, clock, sent = setup
    for _ in range(10):
        monitor.record_response(500)
        clock.now += 40  # never three inside 60 s
        for code in (200, 404, 429, 503):
            monitor.record_response(code)
    assert sent == []


def test_without_a_webhook_the_alert_is_only_logged(setup, monkeypatch, caplog):
    monitor, _, sent = setup
    monkeypatch.setattr(settings, "ALERT_WEBHOOK_URL", None)
    with caplog.at_level(logging.ERROR):
        assert monitor.raise_alert("database_unreachable") is True
        assert monitor.raise_alert("database_unreachable") is False
    assert sent == []
    assert [r.getMessage() for r in caplog.records] == ["ops_alert"]


def test_the_payload_has_only_operational_fields(setup):
    monitor, _, sent = setup
    monitor.raise_alert("email_undeliverable", count=2)
    assert set(sent[0]) == {"text", "condition", "count", "machine"}
    assert "2 organisation notice(s)" in sent[0]["text"]


@pytest.mark.parametrize("failure", ["raises", "refuses"])
def test_webhook_failures_are_contained_and_never_log_the_url(monkeypatch, caplog, failure):
    def post(url, **kwargs):
        if failure == "raises":
            raise httpx.ConnectError(f"cannot reach {url}")
        return httpx.Response(302, headers={"location": "http://elsewhere.example.com"})

    monkeypatch.setattr(alerts.httpx, "post", post)
    with caplog.at_level(logging.WARNING, logger="app.ops"):
        alerts._post(URL, {})
    assert len(caplog.records) == 1
    assert "SECRET-PART" not in caplog.text


@pytest.mark.parametrize("value", ["http://hooks.example.com/x", "hooks.example.com"])
def test_the_webhook_must_be_https(value):
    from app.core.config import Settings

    with pytest.raises(ValueError, match="ALERT_WEBHOOK_URL"):
        Settings(_env_file=None, DATABASE_URL="sqlite://", JWT_SECRET_KEY="k" * 48, ALERT_WEBHOOK_URL=value)


def test_a_failed_readiness_check_alerts(monkeypatch):
    raised = []
    monkeypatch.setattr(alerts.monitor, "raise_alert", lambda condition, count=1: raised.append(condition))

    class Broken:
        def execute(self, *args, **kwargs):
            raise RuntimeError("database down")

        def __getattr__(self, name):
            return lambda *a, **k: None

    app.dependency_overrides[get_db] = lambda: Broken()
    monkeypatch.setattr("app.main.engine", Broken(), raising=False)
    try:
        response = TestClient(app).get("/health/ready")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert raised == ["database_unreachable"]


def test_server_errors_are_counted_from_real_responses(client, monkeypatch):
    seen = []
    monkeypatch.setattr(alerts.monitor, "record_response", seen.append)
    client.get("/health")
    client.get("/no-such-path")
    assert seen == [200, 404]
