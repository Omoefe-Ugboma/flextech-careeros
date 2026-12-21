import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.core.config import ConfigurationError, settings
from app.integrations import openai_client
from app.integrations.openai_client import get_openai_client
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.schemas.cv_extraction import CVExtraction
from app.schemas.job_description import JobDescriptionExtraction
from app.services import ai_safety
from app.services.cv import ai_extractor as cv_ai_extractor
from app.services.cv.ai_extractor import extract_candidate_information
from app.services.job_description import ai_extractor as job_ai_extractor
from app.services.job_description.ai_extractor import extract_job_requirements


BACKEND_DIR = Path(__file__).resolve().parents[1]

JOB_TEXT = (
    "We are hiring a Python developer to build FastAPI services. Required skills: Python, FastAPI and PostgreSQL."
)


@pytest.fixture(autouse=True)
def reset_client_cache():
    """Each test starts and ends without a cached OpenAI client."""
    get_openai_client.cache_clear()
    yield
    get_openai_client.cache_clear()


@pytest.fixture
def no_openai_key(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)

    # Fails the test if anything tries to build a real client.
    constructor = Mock(side_effect=AssertionError("OpenAI() was called"))
    monkeypatch.setattr(openai_client, "OpenAI", constructor)

    return constructor


def fake_client(parsed_output):
    """A stand-in OpenAI client whose responses.parse is recorded."""
    parse = Mock(return_value=SimpleNamespace(output_parsed=parsed_output))
    return SimpleNamespace(responses=SimpleNamespace(parse=parse)), parse


# ---------------------------------------------------------------------
# Startup and import behaviour (fresh interpreter, so module import
# really happens inside the test rather than being cached by pytest).
# ---------------------------------------------------------------------

STARTUP_SCRIPT = """
import sys
import openai

created = []
RealOpenAI = openai.OpenAI

class SpyOpenAI(RealOpenAI):
    def __init__(self, *args, **kwargs):
        created.append(1)
        super().__init__(*args, **kwargs)

# Patch before the application is imported, so any
# 'from openai import OpenAI' in app code receives the spy.
openai.OpenAI = SpyOpenAI

from fastapi.testclient import TestClient
from app.main import app

assert "app.services.cv.ai_extractor" in sys.modules
assert "app.services.job_description.ai_extractor" in sys.modules
assert "app.integrations.openai_client" in sys.modules

with TestClient(app) as client:
    health = client.get("/health")

print("HEALTH_STATUS=%d" % health.status_code)
print("OPENAI_CLIENTS_CREATED=%d" % len(created))
"""


def run_startup_script():
    env = {key: value for key, value in os.environ.items() if not key.startswith("OPENAI_")}

    # Real environment variables take priority over backend/.env, so
    # this guarantees the key is blank whatever .env contains. The
    # database URL points nowhere: startup must not need a connection.
    env.update(
        OPENAI_API_KEY="",
        DATABASE_URL="postgresql+psycopg://nobody:none@127.0.0.1:1/none",
        JWT_SECRET_KEY="startup-test-secret",
        PYTHONDONTWRITEBYTECODE="1",
    )

    return subprocess.run(
        [sys.executable, "-c", STARTUP_SCRIPT],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_application_starts_without_openai_key():
    result = run_startup_script()

    assert result.returncode == 0, result.stderr
    assert "HEALTH_STATUS=200" in result.stdout


def test_openai_client_is_not_created_during_import():
    result = run_startup_script()

    assert result.returncode == 0, result.stderr
    assert "OPENAI_CLIENTS_CREATED=0" in result.stdout


# ---------------------------------------------------------------------
# Missing key: clear configuration error at the point of use.
# ---------------------------------------------------------------------


def test_get_openai_client_without_key_raises_configuration_error(
    no_openai_key,
):
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY is not set"):
        get_openai_client()

    no_openai_key.assert_not_called()


def test_cv_extraction_without_key_raises_configuration_error(no_openai_key):
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY is not set"):
        extract_candidate_information("Jane Doe, Python developer")

    no_openai_key.assert_not_called()


def test_job_extraction_without_key_raises_configuration_error(no_openai_key):
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY is not set"):
        extract_job_requirements(JOB_TEXT)

    no_openai_key.assert_not_called()


def test_missing_key_is_not_cached(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)

    with pytest.raises(ConfigurationError):
        get_openai_client()

    sentinel = object()
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-value")
    monkeypatch.setattr(openai_client, "OpenAI", Mock(return_value=sentinel))

    assert get_openai_client() is sentinel


def test_client_is_created_once_and_reused(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-value")
    constructor = Mock(return_value=object())
    monkeypatch.setattr(openai_client, "OpenAI", constructor)

    first = get_openai_client()
    second = get_openai_client()

    assert first is second
    constructor.assert_called_once_with(
        api_key="sk-test-value",
        timeout=openai_client._operation_timeout(settings.OPENAI_TIMEOUT_SECONDS),
        max_retries=0,
    )


def test_job_description_api_without_key_keeps_existing_failure_response(
    client,
    test_db,
    authenticated_client,
    no_openai_key,
):
    """
    With no key, creating a job still succeeds (201) and is marked
    extraction_failed, exactly as for any other extraction failure.
    """

    user, headers = authenticated_client(email="admin@example.com")

    organization = Organization(
        name="Example Company",
        company_email="company@example.com",
        is_active=True,
        is_verified=True,
    )
    test_db.add(organization)
    test_db.flush()
    test_db.add(
        OrganizationMembership(
            user_id=user.id,
            organization_id=organization.id,
            role="company_admin",
            membership_status="active",
        )
    )
    test_db.commit()

    response = client.post(
        "/api/v1/job-descriptions",
        params={"organization_id": organization.id},
        json={
            "job_title": "Python Developer",
            "original_description": JOB_TEXT,
        },
        headers=headers,
    )

    assert response.status_code == 201

    data = response.json()
    assert data["processing_status"] == "extraction_failed"
    assert data["extracted_data"] is None
    no_openai_key.assert_not_called()


# ---------------------------------------------------------------------
# With a mocked client, extraction behaves exactly as before.
# ---------------------------------------------------------------------


def test_cv_extraction_with_mocked_client(monkeypatch):
    expected = CVExtraction(full_name="Jane Doe", skills=["Python"])
    client, parse = fake_client(expected)
    monkeypatch.setattr(cv_ai_extractor, "get_openai_client", lambda: client)

    result = extract_candidate_information("Jane Doe\nPython developer")

    assert result == expected

    kwargs = parse.call_args.kwargs
    assert kwargs["model"] == settings.OPENAI_MODEL
    assert kwargs["text_format"] is CVExtraction
    assert kwargs["input"][0]["role"] == "system"
    assert kwargs["input"][1]["role"] == "user"
    # Isolated between matching per-request markers, otherwise unchanged.
    assert ai_safety.unwrap_document(kwargs["input"][1]["content"]) == "Jane Doe\nPython developer"


def test_job_extraction_with_mocked_client(monkeypatch):
    expected = JobDescriptionExtraction(required_skills=["Python", "FastAPI"])
    client, parse = fake_client(expected)
    monkeypatch.setattr(job_ai_extractor, "get_openai_client", lambda: client)

    result = extract_job_requirements(JOB_TEXT)

    assert result == expected

    kwargs = parse.call_args.kwargs
    assert kwargs["model"] == settings.OPENAI_MODEL
    assert kwargs["text_format"] is JobDescriptionExtraction
    assert kwargs["input"][1]["role"] == "user"
    assert ai_safety.unwrap_document(kwargs["input"][1]["content"]) == JOB_TEXT


def test_cv_extraction_rejects_unparsed_output(monkeypatch):
    client, _ = fake_client(None)
    monkeypatch.setattr(cv_ai_extractor, "get_openai_client", lambda: client)

    with pytest.raises(ValueError, match="could not extract"):
        extract_candidate_information("Some CV text")


def test_job_extraction_rejects_unparsed_output(monkeypatch):
    client, _ = fake_client(None)
    monkeypatch.setattr(job_ai_extractor, "get_openai_client", lambda: client)

    with pytest.raises(ValueError, match="could not extract"):
        extract_job_requirements(JOB_TEXT)


def test_empty_input_is_rejected_before_client_is_requested(no_openai_key):
    # Input validation runs first, so blank input gives the same
    # ValueError as before, even when AI is not configured.
    with pytest.raises(ValueError, match="cannot be empty"):
        extract_candidate_information("   ")

    with pytest.raises(ValueError, match="cannot be empty"):
        extract_job_requirements("   ")

    no_openai_key.assert_not_called()
