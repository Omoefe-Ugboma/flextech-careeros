"""
CV text extraction with hard limits (Phase 4.1).

The parser runs in a separate process that is terminated if it takes
longer than CV_PARSE_TIMEOUT_SECONDS, so a crafted or broken document
can neither hold a server thread indefinitely nor crash the server.
On Linux (production and CI) the operating system also limits that
process: PARSER_MEMORY_LIMIT_BYTES of address space and no child
processes or threads. A document that needs more is refused. This is
the protection against crafted files that exhaust memory, whatever the
parser version (CVE-2026-150312, CVE-2026-156183;
docs/security/security-assessment.md).

Before any text is read the document must pass these checks:

* PDF: not encrypted, at most CV_MAX_PDF_PAGES pages;
* DOCX: a ZIP archive within ARCHIVE_LIMITS (entries, uncompressed
  size, compression ratio).

Extraction stops as soon as the text exceeds OPENAI_MAX_CV_CHARS: the
document is refused, never cut. Every refusal is a DocumentParseError
whose ``reason`` is a fixed code; parser messages are never passed on,
because they can quote document content.

The functions that run in the child process import nothing from the
application, so the child does not load settings or the database.
"""

import multiprocessing
import multiprocessing.connection
import sys
import threading
import zipfile
from pathlib import Path

from docx import Document
from pypdf import PdfReader


# DOCX archive limits, checked before python-docx opens the file.
ARCHIVE_MAX_ENTRIES = 2000
ARCHIVE_MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
ARCHIVE_MAX_RATIO = 100

# Per parser process. Not a setting: it is sized for the 512 MB machine
# with CV_PARSE_MAX_PROCESSES parsers (1 by default) next to the API.
PARSER_MEMORY_LIMIT_BYTES = 128 * 1024 * 1024


class DocumentParseError(ValueError):
    """The document was refused or could not be read.

    ``reason`` is one of: too_many_pages, encrypted_document, too_long,
    archive_limits, parse_timeout, parse_busy, unreadable_document.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(f"The document could not be processed ({reason}).")
        self.reason = reason


# ---------------------------------------------------------------------
# Parsers (run in the child process)
# ---------------------------------------------------------------------


class _TooLong(Exception):
    pass


def _collect(parts, max_chars: int) -> str:
    collected: list[str] = []
    length = 0

    for text in parts:
        collected.append(text)
        length += len(text) + 1

        if length > max_chars + 1:
            raise _TooLong()

    text = "\n".join(collected).strip()

    if len(text) > max_chars:
        raise _TooLong()

    return text


def extract_text_from_pdf(file_path: str, *, max_pages: int, max_chars: int) -> str:
    reader = PdfReader(file_path)

    if reader.is_encrypted:
        raise DocumentParseError("encrypted_document")

    # Counting pages reads only the page tree, not page content.
    if len(reader.pages) > max_pages:
        raise DocumentParseError("too_many_pages")

    return _collect(((page.extract_text() or "") for page in reader.pages), max_chars)


def check_archive(file_path: str) -> None:
    try:
        with zipfile.ZipFile(file_path) as archive:
            entries = archive.infolist()
    except zipfile.BadZipFile:
        raise DocumentParseError("unreadable_document") from None

    if len(entries) > ARCHIVE_MAX_ENTRIES:
        raise DocumentParseError("archive_limits")

    total = 0

    for entry in entries:
        total += entry.file_size

        if entry.file_size > ARCHIVE_MAX_RATIO * max(entry.compress_size, 1):
            raise DocumentParseError("archive_limits")

    if total > ARCHIVE_MAX_UNCOMPRESSED_BYTES:
        raise DocumentParseError("archive_limits")


def extract_text_from_docx(file_path: str, *, max_chars: int) -> str:
    check_archive(file_path)
    document = Document(file_path)

    return _collect(
        (p.text.strip() for p in document.paragraphs if p.text.strip()),
        max_chars,
    )


def parse_document(file_path: str, max_pages: int, max_chars: int) -> str:
    """Parse one document within the limits (in-process)."""

    extension = Path(file_path).suffix.lower()

    try:
        if extension == ".pdf":
            return extract_text_from_pdf(file_path, max_pages=max_pages, max_chars=max_chars)

        if extension == ".docx":
            return extract_text_from_docx(file_path, max_chars=max_chars)

    except _TooLong:
        raise DocumentParseError("too_long") from None

    raise ValueError("Unsupported CV document format.")


def _limit_this_process() -> None:
    """Limit the calling process for the rest of its life (Linux only).

    Hard limits, so an unprivileged process cannot raise them again. No
    new processes, because each would get a memory allowance of its own.
    An error here refuses the document: it is never parsed unlimited.
    """

    if sys.platform != "linux":
        return  # local development only; see the module docstring

    import resource

    resource.setrlimit(resource.RLIMIT_AS, (PARSER_MEMORY_LIMIT_BYTES, PARSER_MEMORY_LIMIT_BYTES))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))


def _child(target, args, connection) -> None:
    """Child-process entry point: send ("ok", text) or ("error", reason)."""

    try:
        _limit_this_process()
        connection.send(("ok", target(*args)))
    except DocumentParseError as exc:
        connection.send(("error", exc.reason))
    except ValueError as exc:
        # Only the fixed unsupported-format message is passed on.
        unsupported = str(exc) == "Unsupported CV document format."
        connection.send(("unsupported" if unsupported else "error", "unreadable_document"))
    except BaseException:
        connection.send(("error", "unreadable_document"))
    finally:
        connection.close()


# ---------------------------------------------------------------------
# The bounded call (parent side)
# ---------------------------------------------------------------------

_process_lock = threading.Lock()
_process_slots: tuple[int, threading.BoundedSemaphore] | None = None


def _parser_slots(size: int) -> threading.BoundedSemaphore:
    global _process_slots

    with _process_lock:
        if _process_slots is None or _process_slots[0] != size:
            _process_slots = (size, threading.BoundedSemaphore(size))

        return _process_slots[1]


def run_in_child(target, args: tuple, *, timeout: float, max_processes: int):
    """Run ``target(*args)`` in a child process with a wall-clock limit.

    At most ``max_processes`` children run at once; a caller waits for a
    slot no longer than ``timeout`` (else ``parse_busy``). A child still
    running at ``timeout`` is terminated (``parse_timeout``).
    """

    slots = _parser_slots(max_processes)

    if not slots.acquire(timeout=timeout):
        raise DocumentParseError("parse_busy")

    try:
        context = multiprocessing.get_context("spawn")
        receiver, sender = context.Pipe(duplex=False)
        process = context.Process(target=_child, args=(target, args, sender), daemon=True)
        process.start()
        sender.close()

        try:
            # Wake on a result or on the child ending (a crash), not
            # only at the timeout.
            ready = multiprocessing.connection.wait([receiver, process.sentinel], timeout)

            if not ready:
                raise DocumentParseError("parse_timeout")

            if receiver not in ready and not receiver.poll():
                raise DocumentParseError("unreadable_document")

            try:
                kind, value = receiver.recv()
            except EOFError:
                raise DocumentParseError("unreadable_document") from None

        finally:
            # kill, not terminate: SIGTERM can be ignored.
            if process.is_alive():
                process.kill()
            process.join(5)
            receiver.close()

    finally:
        slots.release()

    if kind == "ok":
        return value

    if kind == "unsupported":
        raise ValueError("Unsupported CV document format.")

    raise DocumentParseError(value)


def extract_cv_text(file_path: str) -> str:
    from app.core.config import settings

    return run_in_child(
        parse_document,
        (file_path, settings.CV_MAX_PDF_PAGES, settings.OPENAI_MAX_CV_CHARS),
        timeout=settings.CV_PARSE_TIMEOUT_SECONDS,
        max_processes=settings.CV_PARSE_MAX_PROCESSES,
    )
