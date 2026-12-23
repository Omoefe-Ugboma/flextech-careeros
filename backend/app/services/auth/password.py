"""Password hashing (Argon2id), with a limit on how much runs at once.

One hash or check needs 64 MB by design: that is what makes guessing
expensive. The memory needed must not grow with the number of people
signing in, so at most PASSWORD_HASH_MAX_CONCURRENT run at once and the
rest wait their turn. Measured in
docs/phase-5/04-memory-timeouts-and-performance.md.

The wait is bounded in length and in time. Beyond either, the request is
refused with 503 ``server_busy`` and nothing has been counted or changed.

``holds_password_slot`` takes the turn at the START of an endpoint, so
nobody waits while holding a database connection or a lock. Every
function here also takes a turn itself unless its thread already has one,
so a new caller cannot forget the limit.
"""

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import wraps

from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError, server_busy


logger = logging.getLogger(__name__)

# Use the recommended password hashing algorithm.
# With the Argon2 extra installed, this selects Argon2.
password_hash = PasswordHash.recommended()


class _Turns:
    """A counting lock with a limited queue."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self.running = 0
        self.waiting = 0

    def take(self) -> bool:
        with self._changed:
            if self.running >= settings.PASSWORD_HASH_MAX_CONCURRENT:
                if self.waiting >= settings.PASSWORD_HASH_MAX_WAITING:
                    return False
                self.waiting += 1
                try:
                    if not self._changed.wait_for(
                        lambda: self.running < settings.PASSWORD_HASH_MAX_CONCURRENT,
                        timeout=settings.PASSWORD_HASH_WAIT_SECONDS,
                    ):
                        return False
                finally:
                    self.waiting -= 1
            self.running += 1
            return True

    def give_back(self) -> None:
        with self._changed:
            self.running -= 1
            self._changed.notify()


turns = _Turns()
_this_thread = threading.local()


def _busy() -> AppError:
    logger.warning("Password check refused: too many at once")
    return server_busy()


@contextmanager
def password_slot() -> Iterator[None]:
    """Hold one turn. Inside another ``password_slot`` of the same
    thread this does nothing, so it can be nested safely."""
    if getattr(_this_thread, "holding", False):
        yield
        return
    if not turns.take():
        raise _busy()
    _this_thread.holding = True
    try:
        yield
    finally:
        release_password_slot()


def release_password_slot() -> None:
    """End this thread's turn early. An endpoint that emails calls it
    once the hashing is done: with a slow email provider, everyone's
    sign-in would otherwise wait for that email."""
    if getattr(_this_thread, "holding", False):
        _this_thread.holding = False
        turns.give_back()


def holds_password_slot[**P, R](endpoint: Callable[P, R]) -> Callable[P, R]:
    """For a plain (not async) endpoint that hashes or checks a password.
    Goes directly above ``def``, below the route decorator. The sign-in
    check may have left a transaction open on the endpoint's ``db``; it is
    ended first, so no connection is held while waiting."""

    @wraps(endpoint)
    def with_slot(*args: P.args, **kwargs: P.kwargs) -> R:
        db = kwargs.get("db")
        if isinstance(db, Session):
            db.commit()
        with password_slot():
            return endpoint(*args, **kwargs)

    return with_slot


def hash_password(password: str) -> str:
    """
    Hash a plain-text password using the recommended
    secure password hashing algorithm.
    """
    with password_slot():
        return password_hash.hash(password)


def verify_password(
    plain_password: str,
    hashed_password: str,
) -> bool:
    """
    Verify a plain-text password against its stored hash.
    Returns True when the password matches.
    """
    with password_slot():
        return password_hash.verify(
            plain_password,
            hashed_password,
        )
