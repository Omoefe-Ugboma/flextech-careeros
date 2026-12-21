"""Organisation profile changes on PostgreSQL (Feature D): migration
round trip, the one-pending-change index, status check and cascade.
Opt-in through TEST_DATABASE_URL like the other *_postgres tests."""

import pytest
from alembic import command
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app.models.organization import Organization
from app.models.organization_profile_change import OrganizationProfileChange

from test_processing_postgres import TEST_DATABASE_URL, pg, pg_engine, run_alembic  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

PREVIOUS = "5c2d7e9a1f03"


def organization(factory) -> int:
    with factory() as db:
        org = Organization(name="Acme", company_email="hr@acme.example.com", is_active=True, is_verified=True)
        db.add(org)
        db.commit()
        return org.id


def change(org_id, status="pending"):
    return OrganizationProfileChange(
        organization_id=org_id,
        proposed={"name": "Acme Two"},
        previous={"name": "Acme"},
        status=status,
        requested_by_user_id_snapshot=1,
    )


def test_round_trip(pg, pg_engine):
    org_id = organization(pg)
    run_alembic(pg_engine, command.downgrade, PREVIOUS)
    assert "organization_profile_changes" not in inspect(pg_engine).get_table_names()
    run_alembic(pg_engine, command.upgrade, "head")
    assert "organization_profile_changes" in inspect(pg_engine).get_table_names()
    with pg() as db:
        assert db.get(Organization, org_id).name == "Acme"


def test_only_one_pending_change_per_organisation(pg):
    org_id = organization(pg)
    with pg() as db:
        db.add(change(org_id))
        db.commit()
        db.add(change(org_id))
        with pytest.raises(IntegrityError):
            db.commit()
    with pg() as db:  # decided changes do not count
        db.add_all([change(org_id, "approved"), change(org_id, "rejected"), change(org_id, "superseded")])
        db.commit()


def test_status_is_checked_and_rows_cascade(pg):
    org_id = organization(pg)
    with pg() as db:
        db.add(change(org_id, "maybe"))
        with pytest.raises(IntegrityError):
            db.commit()
    with pg() as db:
        db.add(change(org_id))
        db.commit()
        db.delete(db.get(Organization, org_id))
        db.commit()
        assert db.scalar(select(OrganizationProfileChange)) is None
