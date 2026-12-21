"""
AI extraction failures must be visible in the logs (with a reason),
safe for the client, and never reported as successful processing.
"""

import logging
from types import SimpleNamespace
from unittest.mock import Mock

import httpx2
import openai
import pytest

from app.api import candidates as candidates_api
from app.services.cv import processing as cv_processing
from app.core.config import ConfigurationError, settings
from app.integrations import openai_client
from app.integrations.openai_client import (
    InvalidAIResponseError,
    classify_ai_failure,
    get_openai_client,
    log_ai_failure,
)
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.schemas.cv_extraction import CVExtraction
from app.schemas.job_description import JobDescriptionExtraction


CV_CONTENT = "Jane Doe, 12 Private Lane, jane.private@example.com, Python"

JOB_TEXT = (
    "We are hiring a Python developer to build FastAPI services. Required skills: Python, FastAPI and PostgreSQL."
)


def provider_request():
    return httpx2.Request("POST", "https://api.openai.com/v1/responses")


def provider_status_error(cls, status_code, message="provider said no"):
    response = httpx2.Response(
        status_code,
        request=provider_request(),
        headers={"x-request-id": "req_provider_123"},
    )
    return cls(message, response=response, body=None)


def pydantic_validation_error():
    try:
        JobDescriptionExtraction.model_validate({"required_skills": "Jane Doe's private notes"})
    except Exception as exc:  # pydantic.ValidationError
        return exc

    raise AssertionError("expected a validation error")


@pytest.fixture(autouse=True)
def reset_client_cache():
    get_openai_client.cache_clear()
    yield
    get_openai_client.cache_clear()


# ---------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc, reason",
    [
        (ConfigurationError("OPENAI_API_KEY is not set"), "ai_not_configured"),
        (openai.APITimeoutError(request=provider_request()), "provider_timeout"),
        (openai.APIConnectionError(request=provider_request()), "provider_unreachable"),
        (provider_status_error(openai.RateLimitError, 429), "provider_rate_limited"),
        (provider_status_error(openai.AuthenticationError, 401), "provider_auth_failed"),
        (provider_status_error(openai.PermissionDeniedError, 403), "provider_auth_failed"),
        (provider_status_error(openai.InternalServerError, 500), "provider_error"),
        (provider_status_error(openai.BadRequestError, 400), "provider_error"),
        (openai.ContentFilterFinishReasonError(), "invalid_ai_response"),
        (InvalidAIResponseError("no parsed output"), "invalid_ai_response"),
        (pydantic_validation_error(), "invalid_ai_response"),
        (RuntimeError("bug"), "unexpected_error"),
    ],
)
def test_classify_ai_failure(exc, reason):
    assert classify_ai_failure(exc) == reason


def test_invalid_ai_response_is_still_a_value_error():
    # Existing callers that catch ValueError keep working.
    assert issubclass(InvalidAIResponseError, ValueError)


# ---------------------------------------------------------------------
# What gets logged
# ---------------------------------------------------------------------

LOGGER = logging.getLogger("app.test.ai")


def test_provider_failure_is_logged_as_warning_with_safe_metadata(log_capture):
    exc = provider_status_error(
        openai.RateLimitError,
        429,
        message=f"Rate limit reached while processing: {CV_CONTENT}",
    )

    reason = log_ai_failure(LOGGER, "cv_extraction", exc, cv_document_id=5)

    [record] = log_capture.find("AI extraction failed")

    assert reason == "provider_rate_limited"
    assert record["level"] == "WARNING"
    assert record["operation"] == "cv_extraction"
    assert record["failure_reason"] == "provider_rate_limited"
    assert record["error_type"] == "RateLimitError"
    assert record["provider_status_code"] == 429
    assert record["provider_request_id"] == "req_provider_123"
    assert record["cv_document_id"] == 5
    assert "exception" not in record

    # The provider's message (which may quote CV text) is not logged.
    assert "Jane Doe" not in log_capture.text
    assert "Private Lane" not in log_capture.text


def test_missing_configuration_is_logged_with_setting_name(log_capture):
    log_ai_failure(
        LOGGER,
        "job_description_extraction",
        ConfigurationError(openai_client.MISSING_KEY_MESSAGE),
    )

    [record] = log_capture.find("AI extraction failed")

    assert record["failure_reason"] == "ai_not_configured"
    assert "OPENAI_API_KEY" in record["error"]


def test_invalid_ai_output_logs_fields_not_values(log_capture):
    log_ai_failure(LOGGER, "job_description_extraction", pydantic_validation_error())

    [record] = log_capture.find("AI extraction failed")

    assert record["failure_reason"] == "invalid_ai_response"
    assert record["validation_error_fields"] == ["required_skills"]
    assert record["validation_error_count"] == 1
    assert "private notes" not in log_capture.text


def test_unexpected_failure_is_logged_as_error_with_traceback(log_capture):
    try:
        raise KeyError("output")
    except KeyError as exc:
        log_ai_failure(LOGGER, "cv_extraction", exc)

    [record] = log_capture.find("AI extraction failed")

    assert record["level"] == "ERROR"
    assert record["failure_reason"] == "unexpected_error"
    # Phase 4.1: frames only (file:line:function), never the message
    # or a full traceback, which could quote content.
    assert "exception" not in record
    assert record["traceback_frames"]


# ---------------------------------------------------------------------
# End to end: CV upload
# ---------------------------------------------------------------------


@pytest.fixture
def cv_upload(client, authenticated_client, monkeypatch, tmp_path):
    """Upload a CV with file storage and text extraction stubbed out."""

    _, headers = authenticated_client()

    candidate_id = client.post(
        "/api/v1/candidates",
        json={"full_name": "CV Owner", "email": "cvowner@example.com"},
        headers=headers,
    ).json()["id"]

    cv_path = tmp_path / "cv.pdf"
    cv_path.write_bytes(b"%PDF-1.4")

    def fake_save_cv_file(file):
        return {
            "original_filename": "cv.pdf",
            "stored_filename": "cv_unique.pdf",
            "file_path": str(cv_path),
            "file_type": "pdf",
            "file_size": 8,
        }

    monkeypatch.setattr(candidates_api, "save_cv_file", fake_save_cv_file)
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda path: CV_CONTENT)

    def upload():
        return client.post(
            f"/api/v1/candidates/{candidate_id}/cv",
            data={"data_acknowledgement": "synthetic_data"},
            files={"file": ("cv.pdf", b"%PDF-1.4", "application/pdf")},
            headers={**headers, "X-Request-ID": "trace-cv-upload"},
        )

    return upload


def test_cv_upload_without_openai_key_is_marked_failed_and_logged(
    cv_upload,
    monkeypatch,
    log_capture,
):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
    constructor = Mock(side_effect=AssertionError("OpenAI() was called"))
    monkeypatch.setattr(openai_client, "OpenAI", constructor)

    response = cv_upload()

    assert response.status_code == 201
    data = response.json()
    assert data["processing_status"] == "extraction_failed"
    assert data["extracted_data"] is None
    constructor.assert_not_called()

    [record] = log_capture.find("AI extraction failed")
    assert record["operation"] == "cv_extraction"
    assert record["failure_reason"] == "ai_not_configured"
    assert record["cv_document_id"] == data["id"]
    assert record["request_id"] == "trace-cv-upload"

    # Nothing from the CV appears in the logs.
    assert "Jane Doe" not in log_capture.text
    assert "Private Lane" not in log_capture.text


def test_cv_upload_provider_timeout_is_marked_failed_and_logged(
    cv_upload,
    monkeypatch,
    log_capture,
):
    def time_out(text):
        raise openai.APITimeoutError(request=provider_request())

    monkeypatch.setattr(cv_processing, "extract_candidate_information", time_out)

    response = cv_upload()

    assert response.json()["processing_status"] == "extraction_failed"

    [record] = log_capture.find("AI extraction failed")
    assert record["failure_reason"] == "provider_timeout"
    assert record["level"] == "WARNING"


def test_cv_upload_unexpected_ai_error_is_never_reported_as_processed(
    cv_upload,
    monkeypatch,
    log_capture,
):
    def broken(text):
        raise RuntimeError("bug in extraction code")

    monkeypatch.setattr(cv_processing, "extract_candidate_information", broken)

    response = cv_upload()

    assert response.status_code == 201
    data = response.json()
    assert data["processing_status"] == "extraction_failed"
    assert data["extracted_data"] is None
    assert "bug in extraction code" not in response.text

    [record] = log_capture.find("AI extraction failed")
    assert record["level"] == "ERROR"
    assert record["failure_reason"] == "unexpected_error"
    # Phase 4.1: frames only (file:line:function), never the message
    # or a full traceback, which could quote content.
    assert "exception" not in record
    assert record["traceback_frames"]


def test_cv_upload_success_is_unchanged(cv_upload, monkeypatch, log_capture):
    monkeypatch.setattr(
        cv_processing,
        "extract_candidate_information",
        lambda text: CVExtraction(full_name="Jane Doe", skills=["Python"]),
    )

    response = cv_upload()

    data = response.json()
    assert response.status_code == 201
    assert data["processing_status"] == "processed"
    assert data["extracted_data"]["skills"] == ["Python"]
    assert log_capture.find("AI extraction failed") == []


def test_cv_without_readable_text_is_marked_failed_and_logged(
    cv_upload,
    monkeypatch,
    log_capture,
):
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda path: "   ")

    response = cv_upload()

    assert response.json()["processing_status"] == "failed"

    [record] = log_capture.find("CV text extraction failed")
    assert record["failure_reason"] == "no_readable_text"
    assert record["operation"] == "cv_text_extraction"


# ---------------------------------------------------------------------
# End to end: job description creation
# ---------------------------------------------------------------------


@pytest.fixture
def create_job(client, test_db, authenticated_client):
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

    def create():
        return client.post(
            "/api/v1/job-descriptions",
            params={"organization_id": organization.id},
            json={"job_title": "Python Developer", "original_description": JOB_TEXT},
            headers={**headers, "X-Request-ID": "trace-job-create"},
        )

    return create


def test_job_creation_provider_failure_is_marked_failed_and_logged(
    create_job,
    monkeypatch,
    log_capture,
):
    def rate_limited(description):
        raise provider_status_error(openai.RateLimitError, 429)

    monkeypatch.setattr(
        "app.services.job_description.processing.extract_job_requirements",
        rate_limited,
    )

    response = create_job()

    assert response.status_code == 201
    data = response.json()
    assert data["processing_status"] == "extraction_failed"
    assert data["extracted_data"] is None

    [record] = log_capture.find("AI extraction failed")
    assert record["operation"] == "job_description_extraction"
    assert record["failure_reason"] == "provider_rate_limited"
    assert record["job_description_id"] == data["id"]
    assert record["request_id"] == "trace-job-create"


def test_job_creation_invalid_ai_output_is_marked_failed(
    create_job,
    monkeypatch,
    log_capture,
):
    fake_client = SimpleNamespace(
        responses=SimpleNamespace(parse=Mock(return_value=SimpleNamespace(output_parsed=None)))
    )
    monkeypatch.setattr(
        "app.services.job_description.ai_extractor.get_openai_client",
        lambda: fake_client,
    )

    response = create_job()

    assert response.json()["processing_status"] == "extraction_failed"

    [record] = log_capture.find("AI extraction failed")
    assert record["failure_reason"] == "invalid_ai_response"
    assert record["error_type"] == "InvalidAIResponseError"
