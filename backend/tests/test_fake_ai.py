"""The test-only fake AI provider and email sink (browser acceptance suite).

They must be impossible outside APP_ENV=test, deterministic, offline,
and produce outputs the real pipelines accept.
"""

import json

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.integrations import fake_ai
from app.integrations.openai_client import get_openai_client, parse_structured
from app.schemas.assistant import GroundedAnswerOutput
from app.schemas.cv_extraction import CVExtraction
from app.schemas.interview_preparation import InterviewPreparationOutput
from app.schemas.job_description import JobDescriptionExtraction
from app.services import email

BASE = {"DATABASE_URL": "sqlite://", "JWT_SECRET_KEY": "x" * 48}

CV_TEXT = """Name: Casey Candidate
Headline: Backend engineer
Skills: Python, FastAPI, PostgreSQL
Experience: Software Engineer | Northwind Synthetic | 2021 | 2024 | Built payment APIs; Ran migrations
Education: BSc | Computer Science | Example University
"""


@pytest.mark.parametrize("env", ["production", "development"])
@pytest.mark.parametrize("switch", [{"AI_PROVIDER": "fake"}, {"EMAIL_SINK_DIR": "/tmp/sink"}])
def test_switches_are_refused_outside_test(env, switch):
    with pytest.raises(ValidationError, match="only when APP_ENV=test"):
        Settings(_env_file=None, APP_ENV=env, **BASE, **switch)


def test_switches_are_allowed_in_test():
    s = Settings(_env_file=None, APP_ENV="test", AI_PROVIDER="fake", EMAIL_SINK_DIR="/tmp/sink", **BASE)
    assert s.AI_PROVIDER == "fake"


def test_default_provider_is_openai():
    assert Settings(_env_file=None, APP_ENV="production", COOKIE_SECURE=True, **BASE).AI_PROVIDER == "openai"


@pytest.fixture
def fake_mode(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "fake-ai-test-mode")
    monkeypatch.setattr(settings, "AI_PROVIDER", "fake")


def parse(fmt, text):
    return parse_structured(
        get_openai_client(),
        operation="cv_extraction",
        model="fake",
        messages=[{"role": "user", "content": text}],
        text_format=fmt,
        max_output_tokens=100,
        empty_message="empty",
    )


def test_client_is_fake_only_in_fake_mode(fake_mode):
    assert isinstance(get_openai_client(), fake_ai.FakeOpenAI)


def test_cv_extraction_reads_labelled_lines(fake_mode):
    out = parse(CVExtraction, CV_TEXT)
    assert out.full_name == "Casey Candidate"
    assert out.skills == ["Python", "FastAPI", "PostgreSQL"]
    assert out.work_experience[0].company == "Northwind Synthetic"
    assert out.work_experience[0].responsibilities == ["Built payment APIs", "Ran migrations"]
    assert out.education[0].field_of_study == "Computer Science"


def test_job_extraction(fake_mode):
    text = "Required skills: Python, SQL\nPreferred skills: Docker\nResponsibilities: Build services; Review code"
    out = parse(JobDescriptionExtraction, text)
    assert out.required_skills == ["Python", "SQL"]
    assert out.responsibilities == ["Build services", "Review code"]


def test_interview_questions_from_requirements(fake_mode):
    doc = json.dumps({"candidate": {}, "job": {"requirements": [{"id": "r1", "text": "Python"}]}})
    out = parse(InterviewPreparationOutput, "Data:\n" + doc)
    assert out.questions[0].question == "Describe a project where you used Python."


def test_grounded_answer_cites_or_declines(fake_mode):
    sources = [{"id": "S1", "kind": "cv", "text": "Built payment APIs in Python"}]
    yes = parse(GroundedAnswerOutput, json.dumps({"question": "Have I used Python?", "sources": sources}))
    assert yes.source_ids == ["S1"] and not yes.insufficient_evidence
    no = parse(GroundedAnswerOutput, json.dumps({"question": "Do I know Kubernetes?", "sources": sources}))
    assert no.insufficient_evidence and no.source_ids == []


def test_embeddings_are_deterministic():
    a = fake_ai.FakeOpenAI().embeddings.create(input=["python services"]).data[0].embedding
    b = fake_ai.FakeOpenAI().embeddings.create(input=["python services"]).data[0].embedding
    assert a == b and len(a) == 1536


def test_failure_injection_fails_n_times_then_succeeds(fake_mode):
    import openai

    text = CV_TEXT + "[[fail-ai:2]] unique-marker-1"
    client = fake_ai.FakeOpenAI()
    for _ in range(2):
        with pytest.raises(openai.APIConnectionError):
            client.responses.parse(input=[{"role": "user", "content": text}], text_format=CVExtraction)
    ok = client.responses.parse(input=[{"role": "user", "content": text}], text_format=CVExtraction)
    assert ok.output_parsed.full_name == "Casey Candidate"


def test_failure_count_survives_the_per_request_document_boundary(fake_mode):
    import openai

    from app.services.ai_safety import wrap_document

    text = CV_TEXT + "[[fail-ai:2]] unique-marker-2"
    client = fake_ai.FakeOpenAI()

    def attempt():
        messages = [{"role": "user", "content": wrap_document("CV", text)}]  # a new boundary each time
        return client.responses.parse(input=messages, text_format=CVExtraction)

    for _ in range(2):
        with pytest.raises(openai.APIConnectionError):
            attempt()
    assert attempt().output_parsed.full_name == "Casey Candidate"


def test_email_sink_writes_message_instead_of_sending(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "EMAIL_SINK_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "RESEND_API_KEY", None)
    email.send_email("casey@example.com", "Verify your email", "<a href='https://x.test/verify?token=abc'>Verify</a>")
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    message = json.loads(files[0].read_text(encoding="utf-8"))
    assert message["to"] == "casey@example.com" and "token=abc" in message["html"]
