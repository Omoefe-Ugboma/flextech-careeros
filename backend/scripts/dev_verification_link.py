"""
DEVELOPMENT ONLY: issue an email-verification link for a synthetic account.

    python -m scripts.dev_verification_link someone@example.com

In local development email is usually not delivered (RESEND_API_KEY is
blank), so the verification link created at registration never reaches
anyone and the account can never sign in. This tool asks the normal
verification service for a fresh link, exactly as the "Resend
verification email" button does, and prints it in your terminal. You
then open it in the browser and verify through the real frontend page
and the real POST /api/v1/auth/verify-email endpoint.

Safeguards, checked in this order; any failure stops before anything is
written:

1. APP_ENV must be "development" (the setting defaults to "production").
2. The address must be a synthetic one on exactly example.com.
3. The configured DATABASE_URL must be PostgreSQL on a loopback host,
   naming the careeros_rebuild_dev database.
4. On the same connection that will be written to, the server itself
   must report careeros_rebuild_dev and have the rebuild-only schema
   column, so the original CareerOS database (careeros_db, which lacks
   it) and the test database are refused even if misconfigured.
5. The account must exist, be active and still be unverified; otherwise
   one neutral refusal is shown.

Token handling: the existing service stores only the token's hash,
invalidates earlier unused links and applies the 60-second resend
cooldown. The raw token is printed once to standard output and is never
logged or written anywhere else.

Exit codes: 0 link printed, 1 not eligible or cooldown, 2 refused by a
safeguard.
"""

import sys
from collections.abc import Callable

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.auth.email_verification import (
    VerificationResendCooldownError,
    resend_verification_token,
)
from app.services.email import build_verification_url


ALLOWED_ENVIRONMENT = "development"
ALLOWED_DOMAIN = "example.com"
ALLOWED_DATABASE = "careeros_rebuild_dev"
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
# A column only the rebuild schema has (added by migration b5d18e6c3a90).
REBUILD_SCHEMA_MARKER = ("cv_documents", "processing_attempts")

EXIT_OK = 0
EXIT_NOT_ELIGIBLE = 1
EXIT_REFUSED = 2


class Refused(Exception):
    """A safeguard stopped the tool. The message never contains secrets."""


class NotEligible(Exception):
    """The account cannot be given a link right now."""


def check_environment(app_env: str) -> None:
    if app_env != ALLOWED_ENVIRONMENT:
        raise Refused(
            "APP_ENV is not 'development'. This tool only runs in local "
            "development (APP_ENV defaults to production)."
        )


def normalise_synthetic_email(email: str) -> str:
    address = email.strip().lower()
    local, _, domain = address.partition("@")

    if (
        address.count("@") != 1
        or not local
        or domain != ALLOWED_DOMAIN
        or any(character.isspace() for character in address)
    ):
        raise Refused(
            f"Only synthetic accounts on exactly @{ALLOWED_DOMAIN} are allowed."
        )

    return address


def check_configured_database(database_url: str) -> None:
    """Check the configured URL before any connection is opened."""

    try:
        url = make_url(database_url)
    except ArgumentError:
        raise Refused("DATABASE_URL could not be parsed.") from None

    if url.get_backend_name() != "postgresql":
        raise Refused("DATABASE_URL is not a PostgreSQL database.")

    if (url.host or "").lower() not in LOOPBACK_HOSTS:
        raise Refused("DATABASE_URL does not point to this computer.")

    if url.database != ALLOWED_DATABASE:
        raise Refused(
            f"DATABASE_URL does not name the {ALLOWED_DATABASE} database."
        )


def check_server_identity(db: Session) -> None:
    """Ask the connected server who it is, on the connection that will
    be written to."""

    if db.get_bind().dialect.name != "postgresql":
        raise Refused("The connected database is not PostgreSQL.")

    actual = db.execute(text("SELECT current_database()")).scalar()

    if actual != ALLOWED_DATABASE:
        raise Refused(
            f"The connected server is not the {ALLOWED_DATABASE} database."
        )

    table, column = REBUILD_SCHEMA_MARKER
    has_marker = db.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() "
            "AND table_name = :table AND column_name = :column)"
        ),
        {"table": table, "column": column},
    ).scalar()

    if not has_marker:
        raise Refused(
            "The connected database does not have the CareerOS rebuild schema."
        )


def issue_verification_link(
    email: str,
    *,
    app_env: str,
    database_url: str,
    session_factory: Callable[[], Session],
    verify_server: Callable[[Session], None] | None = None,
) -> str:
    """Run every safeguard, then return a fresh verification link."""

    check_environment(app_env)
    address = normalise_synthetic_email(email)
    check_configured_database(database_url)

    with session_factory() as db:
        (verify_server or check_server_identity)(db)

        try:
            raw_token = resend_verification_token(db, address)
        except VerificationResendCooldownError:
            raise NotEligible(
                "A verification link was issued less than 60 seconds ago "
                "(registration counts). Wait a minute and run this again."
            ) from None

    if raw_token is None:
        raise NotEligible(
            "No eligible account: it must exist, be active and not yet "
            "be verified."
        )

    return build_verification_url(raw_token)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv

    if len(args) != 1:
        print(
            "Usage: python -m scripts.dev_verification_link someone@example.com",
            file=sys.stderr,
        )
        return EXIT_REFUSED

    from app.core.database import SessionLocal

    try:
        link = issue_verification_link(
            args[0],
            app_env=settings.APP_ENV,
            database_url=settings.DATABASE_URL,
            session_factory=SessionLocal,
        )
    except Refused as exc:
        print(f"Refusing: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except NotEligible as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_NOT_ELIGIBLE

    # The only place the raw token ever appears: your terminal.
    print(link)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
