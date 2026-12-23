"""Database pool settings and the optional statement timeout (Phase 3, P5).
The PostgreSQL test is opt-in through TEST_DATABASE_URL."""

import time
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import ConfigurationError, load_settings
from app.core.database import engine_options, install_statement_timeout

from test_config import isolated_env  # noqa: F401  (fixture)
from test_processing_postgres import TEST_DATABASE_URL

PG = "postgresql+psycopg://user:db-secret-value@127.0.0.1:5436/db"
POOLED = "postgresql+psycopg://user:db-secret-value@ep-x-pooler.eu-west-2.aws.neon.tech/db"


def config(url=PG, **overrides):
    values = dict(DATABASE_URL=url, DB_POOL_SIZE=5, DB_MAX_OVERFLOW=10, DB_POOL_TIMEOUT_SECONDS=30,
                  DB_POOL_RECYCLE_SECONDS=1800)  # fmt: skip
    return SimpleNamespace(**(values | overrides))


def test_postgresql_pool_options_come_from_settings():
    options = engine_options(config(DB_POOL_SIZE=3, DB_MAX_OVERFLOW=2, DB_POOL_TIMEOUT_SECONDS=7))
    assert options["pool_size"] == 3 and options["max_overflow"] == 2 and options["pool_timeout"] == 7
    assert options["pool_recycle"] == 1800 and options["pool_pre_ping"] is True
    assert options["hide_parameters"] is True


def test_pooled_hosts_still_disable_prepared_statements():
    assert engine_options(config(POOLED))["connect_args"] == {"prepare_threshold": None}


def test_sqlite_takes_no_pool_sizes():
    options = engine_options(config("sqlite:///./x.db"))
    assert "pool_size" not in options and "max_overflow" not in options


def test_defaults_keep_sqlalchemy_behaviour_and_the_time_limit_is_on(isolated_env):
    built = load_settings(_env_file=None, DATABASE_URL=PG, JWT_SECRET_KEY="k" * 40)
    assert (built.DB_POOL_SIZE, built.DB_MAX_OVERFLOW, built.DB_POOL_TIMEOUT_SECONDS) == (5, 10, 30)
    assert built.DB_STATEMENT_TIMEOUT_MS == 15000


@pytest.mark.parametrize("name, value", [("DB_POOL_SIZE", 0), ("DB_MAX_OVERFLOW", -1), ("DB_STATEMENT_TIMEOUT_MS", -5)])
def test_invalid_pool_settings_are_refused(isolated_env, name, value):
    with pytest.raises(ConfigurationError):
        load_settings(_env_file=None, DATABASE_URL=PG, JWT_SECRET_KEY="k" * 40, **{name: value})


def test_timeout_off_installs_nothing_and_on_installs_one_listener():
    from sqlalchemy import event

    factory = sessionmaker()
    assert install_statement_timeout(factory, 0) is None
    listener = install_statement_timeout(factory, 500)
    assert event.contains(factory, "after_begin", listener)


@pytest.mark.postgres
@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)")
def test_statement_timeout_cancels_a_runaway_query_and_applies_per_transaction():
    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    factory = sessionmaker(bind=engine)
    install_statement_timeout(factory, 200)
    try:
        with factory() as db:
            started = time.perf_counter()
            with pytest.raises(DBAPIError) as caught:
                db.execute(text("SELECT pg_sleep(2)"))
            assert caught.value.orig.sqlstate == "57014"  # query_canceled
            assert time.perf_counter() - started < 1.5
            db.rollback()
            # A new transaction gets the timeout again (SET LOCAL ends with each transaction).
            assert db.execute(text("SHOW statement_timeout")).scalar() == "200ms"
        # Outside the session, the connection has no lasting setting.
        with engine.connect() as conn:
            assert conn.execute(text("SHOW statement_timeout")).scalar() == "0"
    finally:
        engine.dispose()
