"""
DEVELOPMENT ONLY: issue a recruiter invitation link for a synthetic account.

    python -m scripts.dev_invitation_link recruiter@example.com --by admin@example.com
    python -m scripts.dev_invitation_link recruiter@example.com --by admin@example.com --organization-id 3

In local development email is usually not delivered (RESEND_API_KEY is
blank), so an invitation link never reaches anyone and recruiter
acceptance cannot be tried. This tool does what the company
administrator's "Invite" button does, through the same service and the
same access policy, and prints the link in your terminal instead of
emailing it. You then open it in the browser and accept through the real
frontend page and the real /api/v1/invitations endpoints.

Safeguards, checked in this order; any failure stops before anything is
written (the first four are shared with scripts.dev_verification_link):
1. APP_ENV must be "development" (the setting defaults to "production").
2. Both addresses must be synthetic ones on exactly example.com.
3. The configured DATABASE_URL must be PostgreSQL on a loopback host,
   naming the careeros_rebuild_dev database.
4. On the same connection that will be written to, the server itself
   must report careeros_rebuild_dev and have the rebuild schema, and the
   invitations table must exist (migration 8b4e2f6a9c17 applied).
5. The --by account must be active and pass the policy every
   organisation endpoint uses for company administrators: verified email,
   active company_admin membership, organisation active and approved.
6. The normal invitation rules apply unchanged: an existing member or a
   suspended membership is refused, the daily cap counts, and a newer
   invitation replaces the open one to the same address.

What it writes, exactly as the Invite button would: one invitation (the
token is stored only as its hash) and its "invitation.created" audit
event (plus "invitation.superseded" if one was replaced), attributed to
the --by administrator. The raw token is printed once to standard output
and is never logged or written anywhere else.

Exit codes: 0 link printed, 1 not eligible, 2 refused by a safeguard.
"""

import argparse
import sys
from collections.abc import Callable

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import check_organization_access
from app.core.config import settings
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services.email import build_invitation_url
from app.services.organizations import invitations as service
from scripts.dev_verification_link import (
    EXIT_NOT_ELIGIBLE,
    EXIT_OK,
    EXIT_REFUSED,
    NotEligible,
    Refused,
    check_configured_database,
    check_environment,
    check_server_identity,
    normalise_synthetic_email,
)

INVITATIONS_TABLE = "organization_invitations"


def check_server_ready(db: Session) -> None:
    """The shared server identity check, plus the invitations table."""

    check_server_identity(db)
    has_table = db.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_name = :table)"
        ),
        {"table": INVITATIONS_TABLE},
    ).scalar()
    if not has_table:
        raise Refused(
            "The database has no invitations table yet: run "
            "'alembic upgrade head' on careeros_rebuild_dev first."
        )


def _organization_for(db: Session, inviter: User, organization_id: int | None) -> int:
    if organization_id is not None:
        return organization_id
    ids = db.scalars(
        select(OrganizationMembership.organization_id).where(
            OrganizationMembership.user_id == inviter.id,
            OrganizationMembership.role == "company_admin",
            OrganizationMembership.membership_status == "active",
        )
    ).all()
    if len(ids) != 1:
        raise NotEligible(
            "The --by account must administer exactly one organisation "
            "(it administers %d); pass --organization-id." % len(ids)
        )
    return ids[0]


def issue_invitation_link(
    email: str,
    inviter_email: str,
    *,
    organization_id: int | None = None,
    app_env: str,
    database_url: str,
    session_factory: Callable[[], Session],
    verify_server: Callable[[Session], None] | None = None,
) -> str:
    """Run every safeguard, then create an invitation and return its link."""

    check_environment(app_env)
    address = normalise_synthetic_email(email)
    inviter_address = normalise_synthetic_email(inviter_email)
    check_configured_database(database_url)

    with session_factory() as db:
        (verify_server or check_server_ready)(db)

        inviter = db.scalar(select(User).where(User.email == inviter_address))
        if inviter is None or not inviter.is_active:
            raise NotEligible("The --by account does not exist or is not active.")
        organization = _organization_for(db, inviter, organization_id)
        try:
            check_organization_access(
                db, inviter, organization, ["company_admin"], require_verified_organization=True
            )
        except HTTPException as refusal:
            raise NotEligible(f"The --by account cannot invite: {refusal.detail}") from None

        try:
            _, raw_token = service.create_invitation(db, organization, inviter, address)
            db.commit()
        except service.AlreadyMember:
            db.rollback()
            raise NotEligible("That person is already an active member of the organisation.") from None
        except service.CannotJoin:
            db.rollback()
            raise NotEligible("That person's existing membership must be reviewed first.") from None
        except service.InvitationLimitReached:
            db.rollback()
            raise NotEligible("The organisation has reached today's invitation limit.") from None
        except service.InvitationUnavailable:
            db.rollback()
            raise NotEligible("The organisation cannot add members at the moment.") from None

    return build_invitation_url(raw_token)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.dev_invitation_link",
        description="DEVELOPMENT ONLY: print a recruiter invitation link for a synthetic account.",
    )
    parser.add_argument("email", help="Address to invite (on example.com).")
    parser.add_argument("--by", required=True, help="Company administrator sending it (on example.com).")
    parser.add_argument("--organization-id", type=int, help="Needed only if --by administers several organisations.")
    try:
        args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit:
        return EXIT_REFUSED

    from app.core.database import SessionLocal

    try:
        link = issue_invitation_link(
            args.email,
            args.by,
            organization_id=args.organization_id,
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
