"""
Phase 4.1 review corrections, offline (fake clients, no key, no cost).

Finding 1: busy refusal (503 ai_busy) before a generation is counted.
Finding 2: the byte budget covers the complete serialised request.
Finding 3: every logging path carries allowlisted fields and no content.
Finding 4: truncated output, end to end, is never persisted.
"""

import json
from types import SimpleNamespace

import httpx
import openai
from decimal import Decimal
from app.integrations import ai_budget
import pytest
from openai.lib._parsing._responses import type_to_text_format_param

from app.core.config import settings
from app.integrations import openai_client
from app.integrations.openai_client import (
    ATTEMPT_LOG_FIELDS,
    AIInputTooLargeError,
    request_body,
    request_size_bytes,
)
from app.models import JobApplication, JobApplicationEvent
from app.models.job_description import JobDescription
from app.schemas.application_generation import ApplicationGenerationOutput
from app.schemas.cv_extraction import CVExtraction
from app.schemas.job_description import JobDescriptionExtraction
from app.services.cv import ai_extractor as cv_ai
from app.services.job_application import ai_generator
from app.services.job_description import ai_extractor as job_ai
from app.services import ai_safety

from test_application_generation import generate, good_output, state
from test_job_applications import add_approval, create, events_for, job_seeker  # noqa: F401
from test_processing import company  # noqa: F401  (fixture)
from test_openai_safety import (  # noqa: F401  (fixture cv_upload)
    CV_TEXT,
    JOB_TEXT,
    MARKER,
    FakeResponses,
    cv_output,
    cv_upload,
    incomplete,
    install,
    length_error,
    ok_response,
    status_error,
    unexpected,
    validation_error,
)

STANDARD = {"timestamp", "level", "logger", "request_id", "message"}
FAKE_KEY = "sk-test-not-real-0123456789abcdef"


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(openai_client, "_sleep", lambda seconds: None)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", FAKE_KEY)


# =====================================================================
# Finding 2: complete request size
# =====================================================================

OPERATION_INPUTS = {
    "cv_extraction": (
        lambda: cv_ai.extract_candidate_information(CV_TEXT),
        CVExtraction,
        "extraction_model",
        "OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS",
    ),
    "job_description_extraction": (
        lambda: job_ai.extract_job_requirements(JOB_TEXT),
        JobDescriptionExtraction,
        "extraction_model",
        "OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS",
    ),
    "application_generation": (
        lambda: ai_generator.generate_application_content({"skills": []}, {"required_skills": []}),
        ApplicationGenerationOutput,
        "generation_model",
        "OPENAI_GENERATION_MAX_OUTPUT_TOKENS",
    ),
}


def outputs_for(schema):
    return {
        CVExtraction: CVExtraction(full_name="Synthetic"),
        JobDescriptionExtraction: JobDescriptionExtraction(job_title="Synthetic"),
        ApplicationGenerationOutput: ApplicationGenerationOutput(cover_letter="Dear team.", fit_points=[]),
    }[schema]


def recorded_body(call):
    """The body the SDK would build from the recorded parse() arguments."""

    return request_body(
        call["model"],
        call["input"],
        call["text_format"],
        call["max_output_tokens"],
        call["metadata"]["operation"],
    )


@pytest.mark.parametrize("operation", list(OPERATION_INPUTS))
def test_the_measured_body_is_the_body_that_is_sent(monkeypatch, operation):
    run, schema, model, cap = OPERATION_INPUTS[operation]
    responses = FakeResponses(default=ok_response(outputs_for(schema)))
    install(monkeypatch, responses)
    run()
    [call] = responses.calls
    body = recorded_body(call)

    # Every field sent is in the measured body, with the same value.
    assert body["model"] == call["model"] == getattr(settings, model)
    assert body["input"] == call["input"]
    assert body["store"] is call["store"] is False
    assert body["max_output_tokens"] == call["max_output_tokens"] == getattr(settings, cap)
    assert body["metadata"] == call["metadata"]
    # The structured-output format is the SDK's own strict conversion.
    assert body["text"]["format"] == type_to_text_format_param(schema)
    assert body["text"]["format"]["strict"] is True
    assert set(call) - {"timeout", "text_format"} == set(body) - {"text"}


def test_the_size_includes_format_and_schema_metadata():
    messages = [{"role": "user", "content": "x"}]
    body = request_body("m", messages, CVExtraction, 4000, "cv_extraction")
    size = request_size_bytes(body)
    strict = json.dumps(type_to_text_format_param(CVExtraction), ensure_ascii=False)
    plain = json.dumps(CVExtraction.model_json_schema(), ensure_ascii=False)

    assert size > len(strict.encode()) + len(json.dumps(messages).encode())
    assert len(strict) > len(plain)  # the strict format is larger than the plain schema


@pytest.mark.parametrize("operation", list(OPERATION_INPUTS))
def test_byte_budget_boundary_for_every_operation(monkeypatch, operation):
    run, schema, _model, _cap = OPERATION_INPUTS[operation]
    responses = FakeResponses(default=ok_response(outputs_for(schema)))
    install(monkeypatch, responses)
    run()
    size = request_size_bytes(recorded_body(responses.calls[0]))
    responses.calls.clear()

    monkeypatch.setattr(settings, "OPENAI_MAX_INPUT_TOKENS", size - 1)
    with pytest.raises(AIInputTooLargeError) as raised:
        run()
    assert raised.value.limit == "OPENAI_MAX_INPUT_TOKENS"
    assert responses.calls == []  # refused before any request

    monkeypatch.setattr(settings, "OPENAI_MAX_INPUT_TOKENS", size)
    run()  # exactly at the budget is sent
    assert len(responses.calls) == 1


@pytest.mark.parametrize("text", ["plain ascii", "accentué café", "中文简历", "emoji 🙂🚀"])
def test_size_counts_utf8_bytes(text):
    empty = request_size_bytes(request_body("m", [{"role": "user", "content": ""}], CVExtraction, 1, "o"))
    full = request_size_bytes(request_body("m", [{"role": "user", "content": text}], CVExtraction, 1, "o"))
    assert full - empty == len(text.encode("utf-8"))


def test_character_limits_still_apply_first(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_MAX_CV_CHARS", 1000)
    monkeypatch.setattr(settings, "OPENAI_MAX_INPUT_TOKENS", 10**6)
    responses = FakeResponses(default=ok_response(cv_output()))
    install(monkeypatch, responses)
    with pytest.raises(AIInputTooLargeError) as raised:
        cv_ai.extract_candidate_information("x" * 1001)
    assert raised.value.limit == "OPENAI_MAX_CV_CHARS"
    assert responses.calls == []


def test_input_is_never_cut(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_MAX_INPUT_TOKENS", 10**6)
    monkeypatch.setattr(settings, "OPENAI_MAX_CV_CHARS", 60_000)
    responses = FakeResponses(default=ok_response(cv_output()))
    install(monkeypatch, responses)
    text = "y" * 59_000
    cv_ai.extract_candidate_information(text)
    assert ai_safety.unwrap_document(responses.calls[0]["input"][1]["content"]) == text


# =====================================================================
# Finding 1: busy refusal before a generation is counted
# =====================================================================


@pytest.fixture
def generation_ready(client, test_db, job_seeker, monkeypatch):  # noqa: F811
    _user, headers, _, _, job = job_seeker
    application_id = create(client, headers, job.id).json()["id"]
    return application_id, headers


def provider(monkeypatch, *script, default=None):
    responses = FakeResponses(*script, default=default)
    monkeypatch.setattr(ai_generator, "get_openai_client", lambda: SimpleNamespace(responses=responses))
    return responses


def hold_all_slots(monkeypatch, wait=0.1):
    monkeypatch.setattr(settings, "OPENAI_MAX_CONCURRENT_CALLS", 1)
    monkeypatch.setattr(settings, "OPENAI_SLOT_WAIT_SECONDS", wait)
    slot = openai_client._call_slots()
    assert slot.acquire(timeout=1)
    return slot


def test_busy_generation_is_refused_with_503_and_nothing_counted(
    client, test_db, generation_ready, monkeypatch, log_capture
):
    application_id, headers = generation_ready
    responses = provider(monkeypatch, default=ok_response(good_output()))
    before = state(test_db, application_id)
    count, status_before, version = before.generation_count, before.processing_status, before.content_version
    events_before = [e.event_type for e in events_for(test_db, application_id)]

    slot = hold_all_slots(monkeypatch)
    try:
        response = generate(client, headers, application_id, version)
    finally:
        slot.release()

    assert response.status_code == 503
    assert response.json()["code"] == "ai_busy"
    assert response.headers["Retry-After"] == "5"
    row = state(test_db, application_id)
    assert (row.generation_count, row.processing_status, row.content_version) == (count, status_before, version)
    assert row.processing_token is None
    assert [e.event_type for e in events_for(test_db, application_id)] == events_before
    assert responses.calls == []
    assert MARKER not in log_capture.text and FAKE_KEY not in log_capture.text

    # Once a slot is free the same request works and is counted once.
    ok = generate(client, headers, application_id, version)
    assert ok.status_code == 200
    assert state(test_db, application_id).generation_count == count + 1
    assert len(responses.calls) == 1


def test_the_reserved_slot_is_used_by_the_call_and_returned(client, test_db, generation_ready, monkeypatch):
    application_id, headers = generation_ready
    monkeypatch.setattr(settings, "OPENAI_MAX_CONCURRENT_CALLS", 1)
    monkeypatch.setattr(settings, "OPENAI_SLOT_WAIT_SECONDS", 0.1)
    seen = []

    def call():
        # During the provider call the single slot is taken (by this call).
        free = openai_client._call_slots().acquire(timeout=0)
        if free:
            openai_client._call_slots().release()
        seen.append(free)
        return ok_response(good_output())

    provider(monkeypatch, default=call)
    assert generate(client, headers, application_id, 0).status_code == 200
    assert seen == [False]
    # Returned afterwards: available again.
    assert openai_client._call_slots().acquire(timeout=1)
    openai_client._call_slots().release()


def test_a_refused_request_returns_its_reserved_slot(client, test_db, generation_ready, monkeypatch):
    application_id, headers = generation_ready
    monkeypatch.setattr(settings, "OPENAI_MAX_CONCURRENT_CALLS", 1)
    provider(monkeypatch, default=ok_response(good_output()))

    conflict = generate(client, headers, application_id, 99)  # stale version
    assert conflict.status_code == 409

    assert openai_client._call_slots().acquire(timeout=0)  # not leaked
    openai_client._call_slots().release()


# =====================================================================
# Finding 4: truncated output end to end, never persisted
# =====================================================================


def test_cv_upload_with_truncated_output_saves_nothing(monkeypatch, cv_upload, test_db, log_capture):
    responses = FakeResponses(default=incomplete(cv_output()))
    install(monkeypatch, responses)

    data = cv_upload().json()

    assert data["processing_status"] == "extraction_failed"
    assert data["extracted_data"] is None
    assert MARKER not in json.dumps(data)
    assert len(responses.calls) == 1
    assert MARKER not in log_capture.text


def job_post(client, company, description):  # noqa: F811
    organization_id, headers = company
    return client.post(
        "/api/v1/job-descriptions",
        params={"organization_id": organization_id},
        json={"job_title": "Developer", "original_description": description},
        headers=headers,
    )


@pytest.mark.parametrize("form", ["incomplete_status", "length_error", "no_parsed_output"])
def test_job_description_with_truncated_output_saves_nothing(
    client,
    test_db,
    company,
    monkeypatch,
    form,
    log_capture,  # noqa: F811
):
    truncated = JobDescriptionExtraction(job_title=f"Truncated {MARKER}", required_skills=[MARKER])
    outcome = {
        "incomplete_status": incomplete(truncated),
        "length_error": length_error,
        "no_parsed_output": ok_response(None),
    }[form]
    responses = FakeResponses(default=outcome)
    install(monkeypatch, responses)

    response = job_post(client, company, f"Synthetic role: a Python developer with FastAPI experience. {MARKER}")

    assert response.status_code == 201
    data = response.json()
    assert data["processing_status"] == "extraction_failed"
    assert data["extracted_data"] is None
    row = test_db.get(JobDescription, data["id"])
    test_db.refresh(row)
    assert row.extracted_data is None
    assert len(responses.calls) == 1
    assert MARKER not in log_capture.text


def test_job_description_good_then_truncated_never_stores_the_truncated_data(
    client,
    test_db,
    company,
    monkeypatch,  # noqa: F811
):
    good = JobDescriptionExtraction(job_title="Synthetic", required_skills=["Python"])
    install(monkeypatch, FakeResponses(default=ok_response(good)))
    job_id = job_post(client, company, "Synthetic role: a Python developer with FastAPI experience.").json()["id"]
    assert test_db.get(JobDescription, job_id).extracted_data["required_skills"] == ["Python"]

    install(
        monkeypatch,
        FakeResponses(default=incomplete(JobDescriptionExtraction(job_title=MARKER, required_skills=[MARKER]))),
    )
    organization_id, headers = company
    client.patch(
        f"/api/v1/job-descriptions/{job_id}",
        params={"organization_id": organization_id},
        json={"original_description": "Synthetic role: a Go developer with Kubernetes experience."},
        headers=headers,
    )

    test_db.expire_all()
    row = test_db.get(JobDescription, job_id)
    assert MARKER not in json.dumps(row.extracted_data or {})
    assert row.processing_status == "extraction_failed"


def at_token_limit(parsed):
    response = incomplete(parsed)
    response.incomplete_details = SimpleNamespace(reason="max_output_tokens")
    return response


def filtered(parsed):
    response = incomplete(parsed)
    response.incomplete_details = SimpleNamespace(reason="content_filter")
    return response


def approved_application(client, test_db, job_seeker, monkeypatch):  # noqa: F811
    """Generated once (1 used) and approved: (id, headers, approval, snapshot, provider)."""

    user, headers, _, _, job = job_seeker
    responses = provider(monkeypatch, ok_response(good_output()))
    application_id = create(client, headers, job.id).json()["id"]
    first = generate(client, headers, application_id, 0).json()
    row = state(test_db, application_id)
    approval = add_approval(test_db, row, user.id)
    row.content = first["content"]
    test_db.commit()
    row = state(test_db, application_id)
    snapshot = (
        row.content,
        row.content_version,
        row.status,
        row.current_approval_id,
        row.generated_content,
        row.generation_count,
    )
    return application_id, headers, approval, snapshot, responses


TRUNCATED = ApplicationGenerationOutput(cover_letter=f"Dear team {MARKER}", fit_points=[])

# form -> (provider outcome, allowance given back?)
TRUNCATION_FORMS = {
    "incomplete_max_output_tokens": (lambda: at_token_limit(TRUNCATED), True),
    "length_finish_reason_error": (lambda: length_error, True),
    "incomplete_content_filter": (lambda: filtered(TRUNCATED), False),
    "incomplete_no_reason": (lambda: incomplete(TRUNCATED), False),
    "no_parsed_output": (lambda: ok_response(None), False),
}


@pytest.mark.parametrize("form", list(TRUNCATION_FORMS))
def test_truncated_regeneration_saves_nothing_and_refunds_only_at_the_token_limit(
    client,
    test_db,
    job_seeker,
    monkeypatch,
    form,
    log_capture,  # noqa: F811
):
    application_id, headers, approval, snapshot, responses = approved_application(
        client, test_db, job_seeker, monkeypatch
    )
    outcome, refunded = TRUNCATION_FORMS[form]
    responses.script.append(outcome())

    body = generate(client, headers, application_id, snapshot[1]).json()

    after = state(test_db, application_id)
    # Nothing from the truncated response was written; no new version;
    # the approved version, its content and approval are untouched.
    assert (after.content, after.content_version, after.status, after.current_approval_id, after.generated_content) == (
        *snapshot[:3],
        approval.id,
        snapshot[4],
    )
    assert after.processing_status == "generation_failed"
    assert after.processing_token is None
    # Phase 4.1 exception: only output cut off at the output-token limit
    # gives the allowance back; other invalid output stays counted (3.9).
    assert after.generation_count == (snapshot[5] if refunded else snapshot[5] + 1)
    [failed] = [e for e in events_for(test_db, application_id) if e.event_type == "generation_failed"]
    assert failed.details["reason"] == "invalid_ai_response"
    assert failed.details.get("allowance_returned", False) is refunded
    assert MARKER not in json.dumps(body)
    assert MARKER not in log_capture.text
    assert len(responses.calls) == 2  # the first generation and this one, no retry


def test_truncation_refund_happens_exactly_once(client, test_db, job_seeker, monkeypatch):  # noqa: F811
    from app.services.job_application import generation

    application_id, headers, _approval, snapshot, responses = approved_application(
        client, test_db, job_seeker, monkeypatch
    )
    claim = generation.request_generation(
        test_db, user_id=job_seeker[0].id, application_id=application_id, expected_content_version=snapshot[1]
    )
    assert state(test_db, application_id).generation_count == snapshot[5] + 1

    def save():
        return generation._save_failure(
            test_db,
            application_id,
            claim.token,
            "invalid_ai_response",
            actor_user_id=job_seeker[0].id,
            generation_number=claim.generation_number,
            return_allowance=True,
        )

    assert save() is True
    assert save() is False  # repeated processing: the claim is gone
    # An interruption or recovery pass after the refund changes nothing.
    assert (
        generation.finalize_interrupted(
            test_db,
            application_id,
            reason="save_failed",
            guard=[JobApplication.processing_token == claim.token],
            actor_user_id=job_seeker[0].id,
        )
        is False
    )
    row = state(test_db, application_id)
    assert row.generation_count == snapshot[5]  # given back once
    refunds = [e for e in events_for(test_db, application_id) if (e.details or {}).get("allowance_returned")]
    assert len(refunds) == 1
    assert responses.calls and len(responses.calls) == 1  # only the first generation called the provider


def test_a_stale_worker_cannot_refund(client, test_db, job_seeker, monkeypatch):  # noqa: F811
    from app.services.job_application import generation

    application_id, _headers, _approval, snapshot, _ = approved_application(client, test_db, job_seeker, monkeypatch)
    claim = generation.request_generation(
        test_db, user_id=job_seeker[0].id, application_id=application_id, expected_content_version=snapshot[1]
    )
    assert (
        generation._save_failure(
            test_db,
            application_id,
            "not-the-claim-token",
            "invalid_ai_response",
            actor_user_id=job_seeker[0].id,
            generation_number=claim.generation_number,
            return_allowance=True,
        )
        is False
    )
    row = state(test_db, application_id)
    assert (row.generation_count, row.processing_status) == (snapshot[5] + 1, "pending")


def test_successful_generation_is_counted_and_not_refunded(client, test_db, job_seeker, monkeypatch):  # noqa: F811
    application_id, headers, _approval, snapshot, responses = approved_application(
        client, test_db, job_seeker, monkeypatch
    )
    responses.script.append(ok_response(good_output()))
    assert generate(client, headers, application_id, snapshot[1]).status_code == 200
    row = state(test_db, application_id)
    assert row.generation_count == snapshot[5] + 1
    assert row.content_version == snapshot[1] + 1
    assert not any((e.details or {}).get("allowance_returned") for e in events_for(test_db, application_id))


ORDINARY_FAILURES = {
    "timeout": lambda: openai.APITimeoutError(request=httpx.Request("POST", "https://x.invalid")),
    "server_error": lambda: status_error(openai.InternalServerError, 500),
    "quota": lambda: status_error(openai.RateLimitError, 429, "insufficient_quota"),
    "validation": validation_error,
    "content_filter_error": lambda: openai.ContentFilterFinishReasonError(),
    "unexpected": unexpected,
}


@pytest.mark.parametrize("name", list(ORDINARY_FAILURES))
def test_ordinary_failures_stay_counted(client, test_db, job_seeker, monkeypatch, name):  # noqa: F811
    application_id, headers, approval, snapshot, responses = approved_application(
        client, test_db, job_seeker, monkeypatch
    )
    responses.script.append(ORDINARY_FAILURES[name])
    generate(client, headers, application_id, snapshot[1])
    row = state(test_db, application_id)
    assert row.generation_count == snapshot[5] + 1  # Phase 3.9 rule unchanged
    assert (row.content, row.content_version, row.current_approval_id) == (snapshot[0], snapshot[1], approval.id)
    assert row.processing_status == "generation_failed"
    assert not any((e.details or {}).get("allowance_returned") for e in events_for(test_db, application_id))


def test_truncated_response_usage_is_still_logged(client, test_db, job_seeker, monkeypatch, log_capture):  # noqa: F811
    application_id, headers, _approval, snapshot, responses = approved_application(
        client, test_db, job_seeker, monkeypatch
    )
    responses.script.append(at_token_limit(TRUNCATED))
    generate(client, headers, application_id, snapshot[1])
    [line] = [r for r in log_capture.records() if r["message"] == "AI request"][-1:]
    assert line["error_type"] == "AIOutputTruncatedError"
    assert line["usage_output"] is not None and line["response_id"] == "resp_synthetic"
    # Usage is recorded whatever happens to the allowance.
    assert state(test_db, application_id).generation_count == snapshot[5]


# =====================================================================
# Finding 3: every logging path, through the real endpoints
# =====================================================================


def timeout_error():
    return openai.APITimeoutError(request=httpx.Request("POST", "https://x.invalid"))


LOG_PATHS = {
    "success": [ok_response(good_output())],
    "timeout_then_success": [timeout_error, ok_response(good_output())],
    "timeout": [timeout_error],
    "rate_limit_then_success": [
        lambda: status_error(openai.RateLimitError, 429, "rate_limit_exceeded"),
        ok_response(good_output()),
    ],
    "quota": [lambda: status_error(openai.RateLimitError, 429, "insufficient_quota")],
    "auth": [lambda: status_error(openai.AuthenticationError, 401)],
    "server_error": [lambda: status_error(openai.InternalServerError, 500)],
    "validation": [validation_error],
    "truncated": [incomplete(ApplicationGenerationOutput(cover_letter=MARKER, fit_points=[]))],
    "content_filter": [lambda: openai.ContentFilterFinishReasonError()],
    "unexpected": [unexpected],
}


def assert_logs_clean(log_capture, *also_absent):
    text = log_capture.text
    for secret in (MARKER, FAKE_KEY, *also_absent):
        assert secret not in text
    for record in log_capture.records():
        if record["message"] == "AI request":
            assert set(record) - STANDARD <= ATTEMPT_LOG_FIELDS, set(record) - STANDARD - ATTEMPT_LOG_FIELDS
        assert "exception" not in record  # no traceback text anywhere


@pytest.mark.parametrize("path", list(LOG_PATHS))
def test_generation_logging_paths_are_clean(client, test_db, job_seeker, monkeypatch, path, log_capture):  # noqa: F811
    monkeypatch.setattr(settings, "OPENAI_GENERATION_MAX_RETRIES", 1)
    _user, headers, _, _, job = job_seeker
    application_id = create(client, headers, job.id).json()["id"]
    responses = provider(monkeypatch, *LOG_PATHS[path])

    response = generate(client, headers, application_id, 0)
    assert response.status_code in (200, 500)

    attempts = [r for r in log_capture.records() if r["message"] == "AI request"]
    assert len(attempts) == len(responses.calls) >= 1
    assert attempts[-1]["outcome"] == ("success" if "success" in path else attempts[-1]["outcome"])
    if path == "quota":
        assert attempts[0]["outcome"] == "provider_quota_exhausted"
    # Diagnostics stay useful: operation, model, attempt and outcome on every line.
    for line in attempts:
        assert line["operation"] == "application_generation" and line["model"] and line["attempt"] >= 1
    # Prompts and the candidate/job snapshots never appear.
    assert_logs_clean(log_capture, ai_generator.SYSTEM_PROMPT[:60])


@pytest.mark.parametrize("path", ["success", "timeout", "validation", "unexpected", "auth"])
def test_cv_and_job_extraction_logging_paths_are_clean(
    client,
    test_db,
    company,
    cv_upload,
    monkeypatch,
    path,
    log_capture,  # noqa: F811
):
    script = [o if not isinstance(o, SimpleNamespace) else ok_response(cv_output()) for o in LOG_PATHS[path]]
    install(monkeypatch, FakeResponses(*script, default=script[-1]))
    cv_upload()

    job_script = [
        o if not isinstance(o, SimpleNamespace) else ok_response(JobDescriptionExtraction(job_title="S"))
        for o in LOG_PATHS[path]
    ]
    install(monkeypatch, FakeResponses(*job_script, default=job_script[-1]))
    job_post(client, company, f"Synthetic role: a Python developer with FastAPI experience. {MARKER}")

    operations = {r["operation"] for r in log_capture.records() if r["message"] == "AI request"}
    assert operations == {"cv_extraction", "job_description_extraction"}
    assert_logs_clean(log_capture)


def test_busy_refusal_logs_no_content(client, test_db, generation_ready, monkeypatch, log_capture):
    application_id, headers = generation_ready
    provider(monkeypatch, default=ok_response(good_output()))
    slot = hold_all_slots(monkeypatch)
    try:
        assert generate(client, headers, application_id, 0).status_code == 503
    finally:
        slot.release()
    assert_logs_clean(log_capture)


def chat_completion_usage():
    # The shape the SDK really attaches: a Chat Completions usage.
    return SimpleNamespace(
        id="chatcmpl_synthetic",
        usage=SimpleNamespace(
            prompt_tokens=321,
            completion_tokens=4000,
            prompt_tokens_details=SimpleNamespace(cached_tokens=7),
            completion_tokens_details=SimpleNamespace(reasoning_tokens=11),
        ),
    )


def responses_style_completion():
    # The existing test helper's shape (test_openai_safety.length_error).
    return SimpleNamespace(
        id="resp_synthetic_len",
        usage=SimpleNamespace(
            input_tokens=120,
            output_tokens=40,
            input_tokens_details=SimpleNamespace(cached_tokens=0),
            output_tokens_details=SimpleNamespace(reasoning_tokens=0),
        ),
    )


@pytest.mark.parametrize(
    "completion, expected",
    [
        (
            chat_completion_usage,
            {
                "usage_input": 321,
                "usage_output": 4000,
                "usage_cached_input": 7,
                "usage_reasoning": 11,
                "response_id": "chatcmpl_synthetic",
            },
        ),
        (
            responses_style_completion,
            {
                "usage_input": 120,
                "usage_output": 40,
                "usage_cached_input": 0,
                "usage_reasoning": 0,
                "response_id": "resp_synthetic_len",
            },
        ),
    ],
    ids=["chat_completion_usage", "responses_usage"],
)
def test_length_finish_reason_error_usage_is_logged_and_refunded_once(
    client,
    test_db,
    job_seeker,
    monkeypatch,
    log_capture,
    completion,
    expected,  # noqa: F811
):
    application_id, headers, approval, snapshot, responses = approved_application(
        client, test_db, job_seeker, monkeypatch
    )
    responses.script.append(lambda: openai.LengthFinishReasonError(completion=completion()))

    generate(client, headers, application_id, snapshot[1])

    [line] = [r for r in log_capture.records() if r["message"] == "AI request"][-1:]
    assert line["error_type"] == "LengthFinishReasonError"
    assert {key: line.get(key) for key in expected} == expected
    # Allowlist kept: no field outside it, and never the exception text
    # (whose message quotes the usage object) or content.
    assert set(line) - STANDARD <= ATTEMPT_LOG_FIELDS
    assert "length limit" not in log_capture.text
    assert "namespace(" not in log_capture.text
    assert_logs_clean(log_capture)

    # The allowance is given back exactly once; nothing is persisted.
    row = state(test_db, application_id)
    assert row.generation_count == snapshot[5]
    assert (row.content, row.content_version, row.current_approval_id) == (snapshot[0], snapshot[1], approval.id)
    refunds = [e for e in events_for(test_db, application_id) if (e.details or {}).get("allowance_returned")]
    assert len(refunds) == 1


# --- The application-wide spending limit (Phase 5) -------------------------------------


@pytest.mark.parametrize("already_started", [False, True])
def test_the_spending_limit_never_uses_up_a_generation(client, test_db, job_seeker, monkeypatch, already_started):  # noqa: F811
    """Refused before it starts, or, if others spent the rest meanwhile,
    just before the request: either way nothing is sent or used up."""
    application_id, headers, approval, snapshot, responses = approved_application(
        client, test_db, job_seeker, monkeypatch
    )
    monkeypatch.setattr(settings, "AI_DAILY_BUDGET_USD", Decimal(0))
    if already_started:
        monkeypatch.setattr(ai_budget, "ensure_available", lambda db: None)

    answer = generate(client, headers, application_id, snapshot[1])

    after = state(test_db, application_id)
    assert (after.content, after.generation_count, after.current_approval_id) == (snapshot[0], snapshot[5], approval.id)
    assert after.processing_token is None and len(responses.calls) == 1
    if already_started:
        assert after.processing_status == "generation_failed"
        [failed] = [e for e in events_for(test_db, application_id) if e.event_type == "generation_failed"]
        assert failed.details["reason"] == "ai_budget_reached" and failed.details["allowance_returned"] is True
    else:
        assert (answer.status_code, answer.json()["code"]) == (503, "ai_budget_reached")
