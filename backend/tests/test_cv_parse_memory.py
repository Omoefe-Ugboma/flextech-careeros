"""
Operating-system limits on the CV parser process, and what happens to
the API when a crafted document hits them.

The limits exist on Linux only (production, CI). Tests marked
``linux_only`` would use gigabytes without them, so they do not run
elsewhere; run them in a Linux container as an ordinary user, because
root may raise its own limits. The builders are in hostile_documents.py.
"""

import os
import re
import sys
import threading
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

import hostile_documents
import parse_helpers
from app.core.config import Settings, settings
from app.models.cv_document import CVDocument
from app.schemas.cv_extraction import CVExtraction
from app.services.cv import file_service, text_extractor
from app.services.cv import processing as cv_processing
from app.services.cv.text_extractor import DocumentParseError, extract_cv_text, run_in_child

linux_only = pytest.mark.skipif(sys.platform != "linux", reason="the operating-system limits exist on Linux only")

MB = 1024 * 1024
REFUSED = {"unreadable_document", "parse_timeout"}


@pytest.fixture(scope="module")
def documents(tmp_path_factory):
    """Build each document once."""

    folder = tmp_path_factory.mktemp("documents")

    def get(name, build):
        path = folder / name
        if not path.exists():
            path.write_bytes(build())
        return path

    return get


def hostile(documents, name):
    return documents(f"{name}.pdf", hostile_documents.HOSTILE_PDFS[name][1])


def in_child(target, argument="x", timeout=20):
    return run_in_child(target, (argument, 20, 32000), timeout=timeout, max_processes=2)


# ---------------------------------------------------------------------
# The limits and attempts to get round them
# ---------------------------------------------------------------------


def test_the_memory_limit_is_the_reviewed_value():
    # One parser runs next to the API on a 512 MB machine. A change
    # needs the measurements in the security assessment repeated.
    assert text_extractor.PARSER_MEMORY_LIMIT_BYTES == 128 * MB


def test_more_than_two_parsers_cannot_be_configured(monkeypatch):
    assert settings.CV_PARSE_MAX_PROCESSES <= 2
    monkeypatch.setenv("CV_PARSE_MAX_PROCESSES", "3")
    with pytest.raises(ValidationError, match="CV_PARSE_MAX_PROCESSES"):
        Settings()


@linux_only
def test_the_parser_process_has_hard_limits():
    limit = text_extractor.PARSER_MEMORY_LIMIT_BYTES
    assert in_child(parse_helpers.current_limits) == f"({limit}, {limit}) (0, 0)"


@linux_only
def test_memory_beyond_the_limit_is_refused():
    assert in_child(parse_helpers.allocate, "32") == f"allocated {32 * MB}"
    with pytest.raises(DocumentParseError) as raised:
        in_child(parse_helpers.allocate, "128")
    assert raised.value.reason == "unreadable_document"


@linux_only
def test_the_parser_cannot_raise_its_limits():
    assert os.geteuid() != 0, "run as an ordinary user: root may raise its limits"
    assert in_child(parse_helpers.raise_limits) == "ValueError ValueError"


@linux_only
def test_the_parser_cannot_start_processes_or_threads():
    assert os.geteuid() != 0, "run as an ordinary user: root is exempt from the process limit"
    # fork, subprocess, multiprocessing (refused by Python itself in a
    # daemon process), thread.
    assert in_child(parse_helpers.start_processes) == "BlockingIOError BlockingIOError AssertionError RuntimeError"


def test_a_document_is_not_parsed_when_the_limits_cannot_be_set(monkeypatch):
    sent = []

    class Connection:
        send = staticmethod(sent.append)
        close = staticmethod(lambda: None)

    def fail():
        raise OSError("limits unavailable")

    monkeypatch.setattr(text_extractor, "_limit_this_process", fail)
    text_extractor._child(lambda *args: "parsed without limits", (), Connection)
    assert sent == [("error", "unreadable_document")]


def test_a_parser_that_ignores_sigterm_is_still_stopped():
    started = time.perf_counter()
    with pytest.raises(DocumentParseError) as raised:
        in_child(parse_helpers.ignore_sigterm, timeout=3)
    assert raised.value.reason == "parse_timeout"
    assert time.perf_counter() - started < 7  # killed at once, not after the 5 s join


# ---------------------------------------------------------------------
# Crafted documents
# ---------------------------------------------------------------------


@linux_only
@pytest.mark.parametrize("name", hostile_documents.HOSTILE_PDFS)
def test_a_crafted_pdf_is_refused(documents, name):
    path = hostile(documents, name)
    assert path.stat().st_size < file_service.MAX_FILE_SIZE  # it would pass the upload checks
    with pytest.raises(DocumentParseError) as raised:
        extract_cv_text(str(path))
    assert raised.value.reason in REFUSED


@linux_only
def test_a_crafted_docx_is_refused(documents):
    path = documents("hostile.docx", hostile_documents.hostile_docx)
    assert path.stat().st_size < file_service.MAX_FILE_SIZE
    text_extractor.check_archive(str(path))  # it passes the archive limits
    with pytest.raises(DocumentParseError) as raised:
        extract_cv_text(str(path))
    assert raised.value.reason in REFUSED


def _parser_processes() -> list[int]:
    """Resident bytes of each running parser child of this process."""

    found = []
    for folder in Path("/proc").iterdir():
        if not folder.name.isdigit():
            continue
        try:
            status = (folder / "status").read_text()
            command = (folder / "cmdline").read_bytes()
        except OSError:
            continue
        parent = re.search(r"^PPid:\s+(\d+)", status, re.M)
        resident = re.search(r"^VmRSS:\s+(\d+)", status, re.M)
        if parent and int(parent[1]) == os.getpid() and b"spawn_main" in command and resident:
            found.append(int(resident[1]) * 1024)
    return found


@linux_only
@pytest.mark.parametrize("readers", [1, 2])  # 1 is the default
def test_concurrent_attacks_stay_within_the_configured_processes(documents, monkeypatch, readers):
    monkeypatch.setattr(settings, "CV_PARSE_MAX_PROCESSES", readers)
    paths = [hostile(documents, name) for name in ("open_brackets", "to_unicode_streams", "type1_fonts")] * 2
    outcomes = []

    def attack(path):
        try:
            outcomes.append(extract_cv_text(str(path)))
        except DocumentParseError as exc:
            outcomes.append(exc.reason)

    threads = [threading.Thread(target=attack, args=(path,)) for path in paths]
    samples = []
    for thread in threads:
        thread.start()
    while any(thread.is_alive() for thread in threads):
        samples.append(_parser_processes())
        time.sleep(0.01)

    assert len(outcomes) == len(paths)
    assert set(outcomes) <= REFUSED | {"parse_busy"}
    assert max(len(sample) for sample in samples) == readers
    assert max(sum(sample) for sample in samples) <= readers * text_extractor.PARSER_MEMORY_LIMIT_BYTES
    # The slots were given back.
    good = documents("after.pdf", lambda: hostile_documents.realistic_pdf(1))
    assert "Synthetic role 1.0" in extract_cv_text(str(good))


@pytest.mark.parametrize("name", hostile_documents.MALFORMED_PDFS)
def test_a_malformed_pdf_is_read_or_refused_never_an_error(tmp_path, name):
    path = tmp_path / f"{name}.pdf"
    path.write_bytes(hostile_documents.MALFORMED_PDFS[name])
    try:
        text = extract_cv_text(str(path))
    except DocumentParseError as exc:
        assert exc.reason in REFUSED
    else:
        assert isinstance(text, str)  # pypdf repaired it; empty text is refused later


# ---------------------------------------------------------------------
# Realistic CVs must still be read, at the edges of the limits
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, build, minimum_size",
    [
        ("one-page.pdf", lambda: hostile_documents.realistic_pdf(1), 0),
        ("twenty-pages.pdf", lambda: hostile_documents.realistic_pdf(20), 0),
        ("photo.pdf", lambda: hostile_documents.realistic_pdf(2, image=(1200, 1400)), 4.7 * MB),
        ("short.docx", lambda: hostile_documents.realistic_docx(10), 0),
        ("long.docx", lambda: hostile_documents.realistic_docx(600), 0),
        ("photo.docx", lambda: hostile_documents.realistic_docx(40, image=(1200, 1400)), 4.7 * MB),
    ],
)
def test_a_realistic_cv_is_read_within_the_limits(documents, name, build, minimum_size):
    path = documents(name, build)
    assert minimum_size <= path.stat().st_size <= file_service.MAX_FILE_SIZE
    text = extract_cv_text(str(path))
    assert "Python and SQL delivery" in text
    if name == "twenty-pages.pdf":
        assert "Synthetic role 20.29" in text


def test_one_page_over_the_limit_is_refused(documents):
    path = documents("twenty-one-pages.pdf", lambda: hostile_documents.realistic_pdf(21))
    with pytest.raises(DocumentParseError) as raised:
        extract_cv_text(str(path))
    assert raised.value.reason == "too_many_pages"


# ---------------------------------------------------------------------
# The API keeps working
# ---------------------------------------------------------------------


@pytest.fixture
def upload(client, authenticated_client, monkeypatch, tmp_path):
    """Upload through the API with real file checks and real parsing; only
    the AI call is replaced."""

    _, headers = authenticated_client(email="parser@example.com")
    candidate_id = client.post(
        "/api/v1/candidates", json={"full_name": "Parser Test", "email": "parser@example.com"}, headers=headers
    ).json()["id"]
    monkeypatch.setattr(file_service, "CV_STORAGE_DIR", tmp_path / "cvs")
    monkeypatch.setattr(cv_processing, "extract_candidate_information", lambda text: CVExtraction(skills=["Python"]))

    def do_upload(content, name="synthetic.pdf"):
        return client.post(
            f"/api/v1/candidates/{candidate_id}/cv",
            data={"data_acknowledgement": "synthetic_data"},
            files={"file": (name, content, "application/octet-stream")},
            headers=headers,
        )

    return do_upload


@linux_only
def test_the_api_survives_crafted_uploads(client, upload, test_db, documents):
    crafted = [
        (hostile(documents, "open_brackets").read_bytes(), "synthetic.pdf"),
        (hostile(documents, "type1_fonts").read_bytes(), "synthetic.pdf"),
        (documents("hostile.docx", hostile_documents.hostile_docx).read_bytes(), "synthetic.docx"),
    ]
    for content, name in crafted:
        response = upload(content, name)
        assert response.status_code == 201
        assert response.json()["processing_status"] == "failed"
        assert response.json()["processing_failure_reason"] in REFUSED
        assert client.get("/health").status_code == 200

    response = upload(hostile_documents.realistic_pdf(2))
    assert response.json()["processing_status"] == "processed"
    claims = test_db.query(CVDocument.processing_token).all()
    assert claims == [(None,)] * 4


def test_an_oversized_pdf_is_refused_before_parsing(upload, test_db, monkeypatch):
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda path: pytest.fail("the file was parsed"))
    response = upload(b"%PDF-1.4\n" + b"0" * file_service.MAX_FILE_SIZE)
    assert response.status_code == 413
    assert test_db.query(CVDocument).count() == 0
