
import io
import json
import logging

import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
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
def fresh_ai_call_slots():
    # Phase 4.1: an abandoned fake AI call from an earlier test keeps
    # its concurrency slot until it ends (by design). Each test starts
    # with a fresh set so that never limits an unrelated test.
    from app.integrations.openai_client import reset_call_slots

    reset_call_slots()
    yield
    reset_call_slots()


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

        return user, {
            "Authorization": f"Bearer {access_token}"
        }

    return create_authenticated_user


class CapturedLogs:
    """Log output as the application would write it (one JSON per line)."""

    def __init__(self, stream: io.StringIO) -> None:
        self._stream = stream

    @property
    def text(self) -> str:
        return self._stream.getvalue()

    def records(self) -> list[dict]:
        return [
            json.loads(line)
            for line in self.text.splitlines()
            if line.strip()
        ]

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
