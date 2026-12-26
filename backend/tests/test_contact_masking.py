"""Which contact details are masked before CV text goes to the AI, which are
not, and that every AI request with CV text uses the masking.

The one exception is reading an uploaded CV: its purpose is to extract the
email and phone fields, so it sends the full text (and the pages say so).
All numbers are synthetic.
"""

import re
from pathlib import Path

import pytest

from app.schemas.application_generation import ApplicationGenerationOutput
from app.schemas.assistant import GroundedAnswerOutput
from app.services.career import interview
from app.services.cv import ai_extractor
from app.services.job_application import ai_generator
from app.services.job_application.contact_details import (
    EMAIL_MASK,
    PHONE_MASK,
    contains_email,
    contains_phone,
    mask_contact_details,
)
from app.services.job_application.snapshots import build_cv_snapshot
from app.services.rag import answering, chunking

APP = Path(__file__).resolve().parents[1] / "app"

MAURITIAN = [
    "+230 5777 1234",
    "+23057771234",
    "+230-5777-1234",
    "+230.5777.1234",
    "+230/5777/1234",
    "00230 5777 1234",
    "(+230) 5777 1234",
    "230 5777 1234",
    "57771234",
    "5777 1234",
    "5777-1234",
    "5777.1234",
    "5777/1234",
    "57 77 12 34",
    "5 777 1234",
    # Landlines have seven digits.
    "212 3456",
    "2123456",
    "212-3456",
    "+230 212 3456",
]
INTERNATIONAL = [
    "+44 20 7946 0958",
    "+44 (0)20 7946 0958",
    "020 7946 0958",
    "+33 1 23 45 67 89",
    "01 23 45 67 89",
    "+1 (555) 123-4567",
    "+1.555.123.4567",
    "+91 98765 43210",
    "+27 82 123 4567",
    "+971 50 123 4567",
    "+234 803 123 4567",
    "+49 (0) 30/123456",
    "030/123456",
]
CHARACTERS = [
    "5777\u20111234",  # non-breaking hyphen
    "5777\u20131234",  # en dash
    "5777\u20141234",  # em dash
    "+230\u00a05777\u00a01234",  # non-breaking space
    "57\u200b771234",  # invisible character
    "\uff0b\uff12\uff13\uff10 \uff15\uff17\uff17\uff17 \uff11\uff12\uff13\uff14",  # full-width digits
]


@pytest.mark.parametrize("number", MAURITIAN + INTERNATIONAL + CHARACTERS)
def test_supported_phone_formats_are_masked(number):
    masked = mask_contact_details(f"Reach me on {number}, any day")
    assert PHONE_MASK in masked and not any(c.isdigit() for c in masked)
    assert contains_phone(number)


@pytest.mark.parametrize(
    "text",
    ["Tel57771234", "Tel: 212/3456", "Mobile: 612 345 678", "WhatsApp 5777_1234", "Phone no. 212/3456", "FAX:2123456"],
)
def test_a_label_makes_more_shapes_recognisable(text):
    masked = mask_contact_details(text)
    assert masked.endswith(PHONE_MASK) and not any(c.isdigit() for c in masked)


@pytest.mark.parametrize(
    "text",
    [
        "212/3456",
        "612 345 678",
        "5777,1234",
        "5777_1234",
        "M57771234",
        "57771234M",
        "five seven seven seven one two three four",
        "ext 12",
    ],
)
def test_known_limits_are_not_masked(text):
    """Documented in contact_details.py and docs/rag/README.md. A change here
    is welcome, but the documents and the pages' wording must follow."""
    assert mask_contact_details(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "2019/2021",
        "01/2019 - 12/2021",
        "01/01/2019",
        "2018/2019/2020",
        "2020 - 2021/2022",
        "ISO 9001/14001",
        "RFC 7230/7231",
        "1080/1920 px",
        "60 000/80 000 rows",
        "1,250,000 users",
        "AZ-900/AZ-104",
        "Built mobile 1 000 000 user apps",
        "Mobile 2019 - 2021",
        "excel 2019",
    ],
)
def test_ordinary_numbers_are_kept(text):
    assert mask_contact_details(text) == text and not contains_phone(text)


@pytest.mark.parametrize("text", ["1500000", "ID 12345678", "192.168.10.10", "2019-01 - 2021-12"])
def test_other_long_numbers_are_masked_too(text):
    """The safe side: hidden from the AI although not a phone number."""
    assert PHONE_MASK in mask_contact_details(text)


@pytest.mark.parametrize(
    "address", ["a.b+jobs@mail.example.co.uk", "o'neil@example.com", "ren\u00e9@example.com", "x@ex\u00e4mple.mu"]
)
def test_email_addresses_are_masked(address):
    assert mask_contact_details(f"Write to {address}, please") == f"Write to {EMAIL_MASK}, please"
    assert contains_email(address)


def test_an_address_written_in_words_is_not_masked():
    assert mask_contact_details("name [at] example.com") == "name [at] example.com"


def test_long_text_is_fast():
    import time

    started = time.perf_counter()
    for text in ("a" * 40_000, "a@" * 20_000, "a@" + "a." * 20_000, "+1/" * 15_000, "tel: " * 10_000):
        mask_contact_details(text)
    assert time.perf_counter() - started < 5


# ---------------------------------------------------------------------
# Every AI request
# ---------------------------------------------------------------------

CV = {
    "full_name": "Synthetic Person",
    "email": "field@example.com",
    "phone": "+230 5000 0001",
    "location": "Quatre Bornes",
    "professional_headline": "Analyst, head@example.com",
    "professional_summary": "Write to typed@example.com or 5777/1234. Based in Curepipe.",
    "skills": ["Python", "SQL (ask skill@example.com)"],
    "work_experience": [
        {
            "job_title": "Analyst",
            "company": "Northwind, tel 212/3456",
            "location": "Port Louis",
            "responsibilities": ["Built reports; call +44 20 7946 0958"],
        }
    ],
    "education": [{"qualification": "BSc", "institution": "Example, 212 3456"}],
    "projects": [{"name": "Site", "description": "demo by proj@example.com", "technologies": ["Go", "t@example.com"]}],
    "certifications": [{"name": "Cert 57771234", "issuing_organization": "Org"}],
}
PRIVATE = ("@example.com", "5777", "3456", "7946", "5000", "Quatre Bornes", "Port Louis")
JOB = {"job_title": "Analyst", "company_name": "Contoso", "extracted_data": {"required_skills": ["Python"]}}


def _capture(monkeypatch, module, output):
    seen = []
    monkeypatch.setattr(module, "get_openai_client", lambda: None)
    monkeypatch.setattr(module, "parse_structured", lambda *a, **k: seen.append(str(k["messages"])) or output)
    return seen


def test_drafts_interviews_and_search_send_no_recognised_contact_detail(monkeypatch):
    cv_input = ai_generator.build_cv_input(build_cv_snapshot(CV))
    job_input = ai_generator.build_job_input(JOB)
    draft = _capture(monkeypatch, ai_generator, ApplicationGenerationOutput.model_construct())
    ai_generator.generate_application_content(cv_input, job_input)
    prepared = _capture(monkeypatch, interview, None)
    interview.generate_questions(cv_input, job_input)
    answer = _capture(monkeypatch, answering, GroundedAnswerOutput.model_construct())
    chunks = chunking.cv_chunks(CV)
    answering._generate("Python?", [{"id": "S1", "kind": "cv", "text": text} for _, text in chunks])

    for sent in (draft[0], prepared[0], answer[0], str(chunks)):
        assert "Python" in sent and EMAIL_MASK in sent and PHONE_MASK in sent
        assert [p for p in PRIVATE if p in sent] == []
        # Not anonymised, as the pages say: a place typed into the text stays.
        assert "Curepipe" in sent
    # Drafts and interview preparation also send the name.
    assert "Synthetic Person" in draft[0] and "Synthetic Person" in prepared[0]


def test_reading_a_cv_sends_the_full_text(monkeypatch):
    seen = _capture(monkeypatch, ai_extractor, None)
    ai_extractor.extract_candidate_information("Synthetic Person, typed@example.com, 5777 1234")
    assert "typed@example.com" in seen[0] and "5777 1234" in seen[0]


def test_no_ai_request_exists_that_was_not_reviewed_here():
    """A new one must be checked for CV text and added on purpose."""
    calls = re.compile(r"\bparse_structured\(|\bembedder\.embed\(|\bembed_texts\(|\.responses\.|embeddings\.create")
    found = {
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if calls.search(path.read_text(encoding="utf-8")) and "integrations" not in path.parts
    }
    assert found == {
        "services/cv/ai_extractor.py",  # full CV text, unmasked
        "services/job_description/ai_extractor.py",  # an employer's job text, no CV
        "services/job_application/ai_generator.py",  # masked
        "services/career/interview.py",  # masked
        "services/rag/indexing.py",  # masked CV items; job text
        "services/rag/answering.py",  # masked question and CV items; job text
        "services/rag/embedder.py",  # passes on what the two above prepared
    }
