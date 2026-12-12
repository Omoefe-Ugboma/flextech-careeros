"""
Cooperative cancellation for background processing.

A thread cannot be stopped from outside in Python, so long-running
background work (crash recovery) checks a stop event at safe points:
before each database write and while waiting for an AI call. The event
is carried in a context variable, so the processing code needs no extra
parameters, and request handling (which sets no event) is unaffected.

Cancellation is not a processing failure: code that sees
ProcessingCancelledError must stop without writing anything, leaving
the record's claim in place to expire and be recovered later.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar


class ProcessingCancelledError(Exception):
    """Processing was stopped because the application is shutting down."""


_cancel_event: ContextVar[threading.Event | None] = ContextVar(
    "processing_cancel_event", default=None
)


def current_cancel_event() -> threading.Event | None:
    return _cancel_event.get()


def check_cancelled() -> None:
    """Raise ProcessingCancelledError if a stop has been requested."""

    event = _cancel_event.get()

    if event is not None and event.is_set():
        raise ProcessingCancelledError("Processing was cancelled.")


@contextmanager
def cancellation_scope(event: threading.Event) -> Iterator[None]:
    """Make ``event`` the stop signal for processing in this block."""

    token = _cancel_event.set(event)

    try:
        yield
    finally:
        _cancel_event.reset(token)
