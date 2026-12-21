from collections.abc import Generator

from sqlalchemy import create_engine, event, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


# The engine connects lazily: no connection is opened until the
# first query, so importing this module does not require the
# database to be running.
#
# hide_parameters: a database error's text (str(exc), and so any
# traceback that is logged) shows "[SQL parameters hidden ...]" instead
# of the statement's bound values, which can be personal data or
# application content. Defence in depth: code that handles database
# errors must still log only the error type and SQLSTATE.
def connect_args_for(url: str) -> dict:
    """Neon's pooled endpoints ("-pooler" hosts) run PgBouncer in
    transaction mode, where a statement prepared on one server
    connection may not exist on the next. psycopg prepares repeated
    statements automatically; turn that off for pooled hosts only."""
    host = make_url(url).host or ""
    return {"prepare_threshold": None} if "-pooler" in host else {}


def engine_options(config=settings) -> dict:
    """Pool settings (Phase 3). The defaults equal SQLAlchemy's, except
    that connections are recycled after DB_POOL_RECYCLE_SECONDS so one
    closed by the server or the pooler is replaced, not reused. SQLite
    (tests) uses its own pool and takes none of these."""
    options = {
        "pool_pre_ping": True,
        "hide_parameters": True,
        "connect_args": connect_args_for(config.DATABASE_URL),
    }
    if make_url(config.DATABASE_URL).get_backend_name() == "postgresql":
        options |= {
            "pool_size": config.DB_POOL_SIZE,
            "max_overflow": config.DB_MAX_OVERFLOW,
            "pool_timeout": config.DB_POOL_TIMEOUT_SECONDS,
            "pool_recycle": config.DB_POOL_RECYCLE_SECONDS,
        }
    return options


engine = create_engine(settings.DATABASE_URL, **engine_options())

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


def install_statement_timeout(session_factory, milliseconds: int):
    """Every session transaction on PostgreSQL starts with SET LOCAL
    statement_timeout, so one runaway query cannot hold a connection
    indefinitely. SET LOCAL lasts only for the transaction, which keeps
    it correct behind a transaction-mode pooler (PgBouncer, Neon's
    "-pooler" hosts), where a session-level SET would leak to other
    clients. 0 turns it off. Returns the listener, or None when off."""
    if milliseconds <= 0:
        return None

    @event.listens_for(session_factory, "after_begin")
    def _set_timeout(session, transaction, connection):
        if connection.dialect.name == "postgresql":
            connection.exec_driver_sql(f"SET LOCAL statement_timeout = {int(milliseconds)}")

    return _set_timeout


install_statement_timeout(SessionLocal, settings.DB_STATEMENT_TIMEOUT_MS)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
