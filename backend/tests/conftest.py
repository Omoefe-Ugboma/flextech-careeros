import io
import json
import logging

import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.api import auth
from app.services.auth.token import create_access_token
from app.core.logging_config import JsonFormatter, RequestIdFilter


@pytest.fixture(autouse=True)
def disable_processing_recovery(monkeypatch):
    # TestClient runs the app's startup, which would otherwise start
    # the recovery worker against the configured (development)
    # database. Tests that exercise the worker enable it explicitly.
    from app.core.config import settings

    monkeypatch.setattr(settings, "PROCESSING_RECOVERY_ENABLED", False)


@pytest.fixture(autouse=True)
def fresh_alert_monitor(monkeypatch):
    # The real monitor, with nothing remembered from another test and
    # nothing written to disk. No test can reach a real alert channel.
    from app.core import alerts
    from app.core.config import settings

    monkeypatch.setattr(settings, "ALERT_WEBHOOK_URL", None)
    # The state of the computer running the tests is not under test.
    monkeypatch.setattr(settings, "ALERT_MIN_FREE_MEMORY_MB", 0)
    monkeypatch.setattr(settings, "ALERT_MIN_FREE_STORAGE_PERCENT", 0)
    fresh = alerts.AlertMonitor(state_dir=None)
    monkeypatch.setattr(alerts, "monitor", fresh)
    return fresh


@pytest.fixture(autouse=True)
def fresh_ai_call_slots():
    # Phase 4.1: an abandoned fake AI call from an earlier test keeps
    # its concurrency slot until it ends (by design). Each test starts
    # with a fresh set so that never limits an unrelated test.
    from app.integrations.openai_client import reset_call_slots

    reset_call_slots()
    yield
    reset_call_slots()


@pytest.fixture(autouse=True)
def no_real_embeddings(request, monkeypatch):
    # Retrieval never reaches OpenAI from a test, whatever key the local
    # environment holds, unless the test is marked live (opt-in). Tests
    # that exercise retrieval install the deterministic local embedder.
    if request.node.get_closest_marker("live"):
        return

    def blocked(texts):
        raise AssertionError("A test tried to call the real embedding provider.")

    monkeypatch.setattr("app.services.rag.embedder.embed", blocked)


class _TestPrices(dict):
    """Stub clients use invented model names, or none. The real price
    list is tested in test_ai_budget.py."""

    def get(self, model, default=None):
        return super().get(model) or self["gpt-6-luna"]


@pytest.fixture(scope="session", autouse=True)
def spending_store(tmp_path_factory):
    """A database of its own for the AI spending limit, which opens its
    own sessions. The limit itself stays on in every test. For the whole
    session, so fixtures shared by a module are covered too."""
    from app.integrations import ai_budget
    from app.models.ai_spend_event import AISpendEvent

    path = tmp_path_factory.mktemp("ai-spend") / "spend.db"
    store = create_engine(f"sqlite:///{path}", connect_args={"timeout": 30})
    AISpendEvent.__table__.create(store)
    sessions = sessionmaker(bind=store, autoflush=False)
    patch = pytest.MonkeyPatch()
    patch.setattr(ai_budget, "SessionLocal", sessions)
    patch.setattr(ai_budget, "PRICES", _TestPrices(ai_budget.PRICES))
    yield sessions
    patch.undo()
    store.dispose()


@pytest.fixture(autouse=True)
def nothing_spent_yet(spending_store):
    with spending_store() as db:
        db.execute(text("DELETE FROM ai_spend_events"))
        db.commit()


@pytest.fixture(autouse=True)
def erasure_ledger_of_its_own(tmp_path_factory, monkeypatch):
    """Never the working copy's storage/ops."""
    from uuid import uuid4

    from app.services import choice_ledger, erasure_ledger

    path = tmp_path_factory.getbasetemp() / "ledgers" / f"{uuid4().hex}.jsonl"
    monkeypatch.setattr(erasure_ledger, "LEDGER", path)
    monkeypatch.setattr(choice_ledger, "LEDGER", path.with_suffix(".choices.jsonl"))
    return path


@pytest.fixture
def test_db():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    TestingSessionLocal = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
    )

    Base.metadata.create_all(bind=test_engine)

    db = TestingSessionLocal()

    yield db

    db.close()
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


@pytest.fixture
def client(test_db):
    def override_get_db():
        yield test_db

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def disable_real_email_delivery(monkeypatch):
    def mock_email_delivery(**kwargs):
        return None

    monkeypatch.setattr(
        auth,
        "send_verification_email",
        mock_email_delivery,
    )

    monkeypatch.setattr(
        auth,
        "send_password_reset_email",
        mock_email_delivery,
    )

    monkeypatch.setattr(
        auth,
        "send_registration_notice_email",
        mock_email_delivery,
    )

    # Last line of defence: no test may reach the real email provider,
    # whatever key the local environment holds. A test that exercises
    # the provider path patches this itself (its patch replaces this).
    # send_email turns any exception into a delivery failure, so the
    # attempt is recorded and fails the test afterwards.
    attempts = []

    def provider_blocked(params, options=None):
        attempts.append(params.get("subject"))
        raise RuntimeError("The real email provider is blocked in tests.")

    monkeypatch.setattr("app.services.email.resend.Emails.send", provider_blocked)
    # One delivery attempt by default: the existing tests describe a single
    # send. tests/test_email_retry.py covers retries with the real defaults.
    from app.core.config import settings as _email_settings

    monkeypatch.setattr(_email_settings, "EMAIL_SEND_ATTEMPTS", 1)
    yield
    assert attempts == [], f"A test tried to call the real email provider: {attempts}"


@pytest.fixture
def authenticated_client(client, test_db):
    from app.models.user import User
    from app.models.user_role import UserRole

    def create_authenticated_user(
        email="jobseeker@example.com",
        role="job_seeker",
    ):
        user = User(
            email=email,
            hashed_password="test-password-hash",
            is_active=True,
            is_verified=True,
        )

        test_db.add(user)
        test_db.flush()

        test_db.add(
            UserRole(
                user_id=user.id,
                role=role,
            )
        )

        test_db.commit()

        access_token = create_access_token(user.id)

        return user, {"Authorization": f"Bearer {access_token}"}

    return create_authenticated_user


class CapturedLogs:
    """Log output as the application would write it (one JSON per line)."""

    def __init__(self, stream: io.StringIO) -> None:
        self._stream = stream

    @property
    def text(self) -> str:
        return self._stream.getvalue()

    def records(self) -> list[dict]:
        return [json.loads(line) for line in self.text.splitlines() if line.strip()]

    def find(self, message: str) -> list[dict]:
        return [r for r in self.records() if r["message"] == message]


@pytest.fixture
def log_capture():
    """
    Capture logs through the application's own filter and formatter,
    so tests see exactly what production log output would contain
    (request IDs, structured fields, redaction).
    """

    stream = io.StringIO()

    handler = logging.StreamHandler(stream)
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    previous_level = root.level

    root.addHandler(handler)
    root.setLevel(logging.DEBUG)

    yield CapturedLogs(stream)

    root.removeHandler(handler)
    root.setLevel(previous_level)
