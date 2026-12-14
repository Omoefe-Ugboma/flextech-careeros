"""
The application engine hides SQL parameters in database errors
(hide_parameters=True in app.core.database).

The application engine itself is never connected here: it points at
the development database. Each behaviour test builds a throwaway engine
with the application engine's own hide_parameters value, so removing the
setting from app.core.database makes these tests fail. The PostgreSQL
tests use the guarded test database and temporary tables only.
"""

import logging
import traceback

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core import database

MARKER = "SYNTHETIC-HIDDEN-PARAMETER-MARKER"
HIDDEN = "[SQL parameters hidden due to hide_parameters=True]"


def app_like_engine(url, **options):
    """A test engine configured like the application's for parameters."""

    return create_engine(url, hide_parameters=database.engine.hide_parameters, **options)


def full_text(exc: BaseException) -> str:
    return "".join(traceback.format_exception(exc))


def duplicate_insert_error(engine) -> IntegrityError:
    with engine.connect() as connection:
        connection.execute(text("CREATE TEMPORARY TABLE probe (value TEXT UNIQUE)"))
        connection.execute(text("INSERT INTO probe (value) VALUES (:value)"), {"value": MARKER})
        with pytest.raises(IntegrityError) as raised:
            connection.execute(text("INSERT INTO probe (value) VALUES (:value)"), {"value": MARKER})
        connection.rollback()
    return raised.value


def test_application_engine_hides_parameters():
    assert database.engine.hide_parameters is True
    # The existing option is unchanged.
    assert database.engine.pool._pre_ping is True


def test_ordinary_queries_are_unaffected():
    engine = app_like_engine("sqlite://")
    with engine.connect() as connection:
        connection.execute(text("CREATE TABLE probe (value TEXT)"))
        connection.execute(text("INSERT INTO probe (value) VALUES (:value)"), {"value": MARKER})
        # Parameters are still bound and results returned in full.
        assert connection.scalar(
            text("SELECT value FROM probe WHERE value = :value"), {"value": MARKER}
        ) == MARKER


def test_parameters_hidden_from_exception_text_and_traceback():
    exc = duplicate_insert_error(app_like_engine("sqlite://"))

    assert MARKER not in str(exc)
    assert MARKER not in full_text(exc)
    assert HIDDEN in str(exc)
    # The statement (with placeholders, not values) is still shown.
    assert "INSERT INTO probe (value) VALUES (?)" in str(exc)


def test_without_the_setting_the_marker_would_appear():
    """Control: the marker does reach the text without the setting, so
    the tests above would detect its removal."""

    exc = duplicate_insert_error(create_engine("sqlite://"))
    assert MARKER in str(exc)
    assert MARKER in full_text(exc)


def test_a_logged_traceback_does_not_contain_the_parameters(log_capture):
    """What the generic exception handler would write (logger.exception
    through the application's JSON formatter)."""

    exc = duplicate_insert_error(app_like_engine("sqlite://"))
    try:
        raise exc
    except IntegrityError:
        logging.getLogger("test.database").exception("Unhandled exception")

    [record] = log_capture.find("Unhandled exception")
    assert "IntegrityError" in record["exception"]
    assert HIDDEN in record["exception"]
    assert MARKER not in log_capture.text


# ---------------------------------------------------------------------
# PostgreSQL (guarded test database; temporary tables only)
# ---------------------------------------------------------------------

def pg_engine_like_app():
    from test_processing_postgres import TEST_DATABASE_URL, assert_safe_test_database

    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)")
    assert_safe_test_database(TEST_DATABASE_URL)
    return app_like_engine(TEST_DATABASE_URL, pool_pre_ping=True)


@pytest.mark.postgres
def test_postgres_error_without_data_in_its_message():
    """A statement timeout (as for a lock or deadlock error): the
    parameters are hidden and the SQLSTATE is still available."""

    engine = pg_engine_like_app()
    try:
        with engine.connect() as connection:
            connection.execute(text("SET statement_timeout = '50ms'"))
            with pytest.raises(OperationalError) as raised:
                connection.execute(
                    text("SELECT pg_sleep(1), CAST(:value AS TEXT)"), {"value": MARKER}
                )
            connection.rollback()
    finally:
        engine.dispose()

    exc = raised.value
    assert exc.orig.sqlstate == "57014"  # query_canceled
    assert HIDDEN in str(exc)
    assert MARKER not in str(exc)
    assert MARKER not in full_text(exc)


@pytest.mark.postgres
def test_postgres_own_message_can_still_quote_data():
    """The limit of the setting: PostgreSQL's own message (here the
    DETAIL of a unique violation) quotes the value. Only the parameters
    line is hidden, which is why database errors are still handled
    explicitly and logged by type and SQLSTATE only."""

    engine = pg_engine_like_app()
    try:
        exc = duplicate_insert_error(engine)
    finally:
        engine.dispose()

    assert exc.orig.sqlstate == "23505"  # unique_violation
    assert HIDDEN in str(exc)
    assert "[parameters:" not in str(exc)
    assert f"Key (value)=({MARKER}) already exists" in str(exc)
