
from types import SimpleNamespace

from app.services.cv import text_extractor


def test_extract_pdf_text(monkeypatch, tmp_path):
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")

    fake_pages = [
        SimpleNamespace(extract_text=lambda: "John Doe"),
        SimpleNamespace(extract_text=lambda: "Python Developer"),
    ]

    monkeypatch.setattr(
        text_extractor,
        "PdfReader",
        lambda _: SimpleNamespace(pages=fake_pages, is_encrypted=False),
    )

    # Phase 4.1: extract_cv_text runs parse_document in a child process,
    # where this monkeypatch would not apply; test the parser itself.
    # The child process is covered by tests/test_cv_parse_limits.py.
    extracted_text = text_extractor.parse_document(str(pdf_path), 20, 60000)

    assert extracted_text == "John Doe\nPython Developer"
