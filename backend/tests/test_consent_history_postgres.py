"""Consent history on PostgreSQL: joins, ordering, paging and view
de-duplication against the migrated schema (JSONB details, real
timestamps). Opt-in through TEST_DATABASE_URL like the other
*_postgres tests."""

import pytest

from app.models import Candidate, CandidateOrganizationAccess
from app.models.candidate_access_audit_event import CandidateAccessAuditEvent
from app.models.organization import Organization
from app.models.user import User
from app.services import consent_history

from test_processing_postgres import TEST_DATABASE_URL, pg, pg_engine  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]


def seed(factory, events: int):
    with factory() as db:
        staff = User(email="staff@acme.example.com", full_name="Sam Staff", hashed_password="x", is_active=True)
        owner = User(email="cal@example.com", full_name="Cal", hashed_password="x", is_active=True)
        org = Organization(name="Acme", company_email="hr@acme.example.com", is_active=True, is_verified=True)
        db.add_all([staff, owner, org])
        db.flush()
        cand = Candidate(user_id=owner.id, full_name="Cal Candidate", email="cal@example.com")
        db.add(cand)
        db.flush()
        db.add(
            CandidateOrganizationAccess(
                candidate_id=cand.id, organization_id=org.id, requested_by_user_id=staff.id, access_status="granted"
            )
        )
        for i in range(events):
            db.add(
                CandidateAccessAuditEvent(
                    candidate_id=cand.id,
                    organization_id=org.id,
                    actor_user_id=staff.id,
                    candidate_id_snapshot=cand.id,
                    organization_id_snapshot=org.id,
                    actor_user_id_snapshot=staff.id,
                    event_type="requested" if i % 2 == 0 else "viewed_profile",
                    previous_status=None,
                    new_status="pending",
                    details={"n": i},
                )
            )
        db.commit()
        return owner.id, org.id, cand.id, staff.id


def test_paging_and_totals(pg):
    owner_id, org_id, cand_id, _ = seed(pg, 25)
    with pg() as db:
        owner = db.get(User, owner_id)
        first = consent_history.candidate_history(db, user=owner, limit=10, offset=0)
        last = consent_history.candidate_history(db, user=owner, limit=10, offset=20)
        assert first.total == 25 and len(first.items) == 10 and len(last.items) == 5
        ids = [e["id"] for e in first.items]
        assert ids == sorted(ids, reverse=True)
        org = consent_history.organization_history(db, organization_id=org_id, event_type="requested")
        assert org.total == 13 and {e["candidate_label"] for e in org.items} == {"Cal Candidate"}
        platform = consent_history.platform_history(db, organization_id=org_id, limit=100)
        assert platform.total == 25 and {e["candidate_id"] for e in platform.items} == {cand_id}


def test_view_recorded_once_within_window(pg):
    _, org_id, cand_id, staff_id = seed(pg, 0)
    with pg() as db:
        for _ in range(3):
            consent_history.record_view(
                db, candidate_id=cand_id, organization_id=org_id, actor_user_id=staff_id, kind="cvs"
            )
        page = consent_history.platform_history(db, organization_id=org_id, event_type="viewed_cvs")
        assert page.total == 1
