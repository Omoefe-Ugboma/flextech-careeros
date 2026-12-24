"""
Phase 4.1 AC-11: CV parsing limits. Synthetic files generated here.

The child process is real (spawn); each test that runs it costs about
half a second to start.
"""

import io
import threading
import time
import zipfile

import pytest
from docx import Document
from pypdf import PdfWriter

import parse_helpers
from app.core.config import Settings, settings
from app.services.cv import text_extractor
from app.services.cv.text_extractor import (
    ARCHIVE_MAX_ENTRIES,
    DocumentParseError,
    extract_cv_text,
    parse_document,
    run_in_child,
)

MARKER = "P41-PARSE-MARKER-71ab"


def pdf(path, pages, text=None):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(200, 200)
    if text is not None:
        writer.add_metadata({"/Title": "synthetic"})
    path.write_bytes(_bytes(writer))
    return path


def _bytes(writer):
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def text_pdf(path, lines):
    """A PDF whose pages carry text (pypdf has no text drawing, so the
    content stream is written by hand)."""

    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    for line in lines:
        page = writer.add_blank_page(600, 200)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)}),
            }
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 10 100 Td ({line}) Tj ET".encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    path.write_bytes(_bytes(writer))
    return path


def docx(path, paragraphs):
    document = Document()
    for text in paragraphs:
        document.add_paragraph(text)
    document.save(str(path))
    return path


# ---------------------------------------------------------------------
# In-process checks (fast)
# ---------------------------------------------------------------------


def test_page_limit_is_checked_before_any_page_text_is_read(tmp_path, monkeypatch):
    path = pdf(tmp_path / "pages.pdf", 21)
    read = []
    original = text_extractor.PdfReader

    class Watching(original):
        @property
        def pages(self):
            pages = super().pages
            read.append(len(pages))
            return pages

    monkeypatch.setattr(text_extractor, "PdfReader", Watching)

    with pytest.raises(DocumentParseError) as raised:
        parse_document(str(path), 20, 60000)
    assert raised.value.reason == "too_many_pages"
    assert read == [21]  # counted once, no page iterated for text

    assert parse_document(str(pdf(tmp_path / "ok.pdf", 20)), 20, 60000) == ""


def test_encrypted_pdf_is_refused(tmp_path):
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    writer.encrypt("synthetic-password")
    path = tmp_path / "locked.pdf"
    path.write_bytes(_bytes(writer))

    with pytest.raises(DocumentParseError) as raised:
        parse_document(str(path), 20, 60000)
    assert raised.value.reason == "encrypted_document"


def test_pdf_text_is_extracted_and_over_long_text_stops(tmp_path):
    path = text_pdf(tmp_path / "text.pdf", ["Synthetic Candidate", "Python Developer"])
    assert parse_document(str(path), 20, 60000) == "Synthetic Candidate\nPython Developer"

    with pytest.raises(DocumentParseError) as raised:
        parse_document(str(path), 20, 25)
    assert raised.value.reason == "too_long"


def test_docx_text_and_length_limit(tmp_path):
    path = docx(tmp_path / "cv.docx", ["Synthetic Candidate", "", "Python"])
    assert parse_document(str(path), 20, 60000) == "Synthetic Candidate\nPython"

    long_doc = docx(tmp_path / "long.docx", ["x" * 400] * 10)
    with pytest.raises(DocumentParseError) as raised:
        parse_document(str(long_doc), 20, 1000)
    assert raised.value.reason == "too_long"


def make_zip(path, entries):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return path


@pytest.mark.parametrize(
    "name, entries",
    [
        ("too_many", [(f"word/f{i}.xml", b"x") for i in range(ARCHIVE_MAX_ENTRIES + 1)]),
        ("high_ratio", [("word/document.xml", b"\0" * (5 * 1024 * 1024))]),
        ("too_large", [(f"word/f{i}.bin", bytes(range(256)) * 4096 * 5) for i in range(11)]),
    ],
)
def test_docx_archive_limits(tmp_path, name, entries):
    path = make_zip(tmp_path / f"{name}.docx", entries)
    with pytest.raises(DocumentParseError) as raised:
        parse_document(str(path), 20, 60000)
    assert raised.value.reason == "archive_limits"


def test_not_a_zip_is_unreadable(tmp_path):
    path = tmp_path / "fake.docx"
    path.write_bytes(b"not a zip")
    with pytest.raises(DocumentParseError) as raised:
        parse_document(str(path), 20, 60000)
    assert raised.value.reason == "unreadable_document"


# ---------------------------------------------------------------------
# The child process (real)
# ---------------------------------------------------------------------


def test_extract_cv_text_runs_in_a_child_process_with_settings(tmp_path, monkeypatch):
    path = text_pdf(tmp_path / "text.pdf", ["Synthetic Candidate"])
    assert extract_cv_text(str(path)) == "Synthetic Candidate"

    monkeypatch.setattr(settings, "CV_MAX_PDF_PAGES", 1)
    with pytest.raises(DocumentParseError) as raised:
        extract_cv_text(str(pdf(tmp_path / "two.pdf", 2)))
    assert raised.value.reason == "too_many_pages"


def test_a_hanging_parser_is_terminated_at_the_timeout(tmp_path):
    started = time.perf_counter()
    with pytest.raises(DocumentParseError) as raised:
        run_in_child(parse_helpers.hang, ("x", 1, 1), timeout=1.5, max_processes=2)
    elapsed = time.perf_counter() - started
    assert raised.value.reason == "parse_timeout"
    assert elapsed < 10


def test_a_crashing_parser_is_reported_at_once(tmp_path):
    started = time.perf_counter()
    with pytest.raises(DocumentParseError) as raised:
        run_in_child(parse_helpers.crash, ("x", 1, 1), timeout=20, max_processes=2)
    assert raised.value.reason == "unreadable_document"
    assert time.perf_counter() - started < 10  # not the 20 s timeout


def test_unsupported_format_keeps_its_message(tmp_path):
    path = tmp_path / "cv.txt"
    path.write_text("synthetic")
    with pytest.raises(ValueError, match="Unsupported CV document format."):
        extract_cv_text(str(path))


def test_at_most_the_configured_number_of_parsers_run_at_once():
    results = []

    def worker():
        results.append(run_in_child(parse_helpers.slow_ok, ("x", 1, 1), timeout=15, max_processes=1))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    started = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join(40)

    # Each child sleeps 0.5 s; with one slot they ran one after the other.
    assert results == ["slow but fine", "slow but fine"]
    assert time.perf_counter() - started >= 1.0


def test_one_cv_is_read_at_a_time_unless_configured_otherwise(monkeypatch, tmp_path):
    # Risk D-6: two crafted CVs at the busiest moment left too little memory.
    assert Settings.model_fields["CV_PARSE_MAX_PROCESSES"].default == 1

    used = []
    monkeypatch.setattr(text_extractor, "run_in_child", lambda *a, max_processes, **k: used.append(max_processes))
    monkeypatch.setattr(settings, "CV_PARSE_MAX_PROCESSES", 1)
    extract_cv_text(str(tmp_path / "cv.pdf"))
    assert used == [1]


def test_cvs_that_arrive_together_wait_their_turn_and_are_all_read(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "CV_PARSE_MAX_PROCESSES", 1)
    monkeypatch.setattr(text_extractor, "parse_document", parse_helpers.record_overlap)
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(extract_cv_text(str(tmp_path / "cv.pdf")))) for _ in range(3)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert results == ["alone"] * 3


def test_a_slot_that_never_frees_gives_parse_busy(monkeypatch):
    slots = text_extractor._parser_slots(1)
    assert slots.acquire(timeout=1)
    try:
        with pytest.raises(DocumentParseError) as raised:
            run_in_child(parse_helpers.slow_ok, ("x", 1, 1), timeout=0.3, max_processes=1)
        assert raised.value.reason == "parse_busy"
    finally:
        slots.release()


def test_parser_messages_never_cross_the_process_boundary(log_capture):
    with pytest.raises(DocumentParseError) as raised:
        run_in_child(parse_helpers.fail_with_message, ("x", 1, 1), timeout=15, max_processes=1)
    assert raised.value.reason == "unreadable_document"
    assert MARKER not in str(raised.value)
    assert MARKER not in log_capture.text
