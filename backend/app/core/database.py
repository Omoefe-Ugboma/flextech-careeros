from collections.abc import Generator

from sqlalchemy import create_engine, make_url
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


engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    hide_parameters=True,
    connect_args=connect_args_for(settings.DATABASE_URL),
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
