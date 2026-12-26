"""scripts/seed_showcase.py: refusals, content, repeat runs, reset and isolation."""

from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.models.ai_usage_event import AIUsageEvent
from app.models.audit_event import AuditEvent
from app.models.email_outbox import EmailOutbox
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services import ai_safety
from app.services.auth.token import create_access_token
from app.services.career import insights
from scripts import seed_demo, seed_showcase
from scripts.showcase_data import APPLICATIONS, CANDIDATES, DOMAIN, INTERVIEWS, JOBS, ORGANIZATIONS, SHARING, STAFF

PASSWORD = "a-long-showcase-password"
YES = "--synthetic-data-only"


@pytest.fixture
def run(monkeypatch, tmp_path, test_db):
    factory = sessionmaker(bind=test_db.get_bind(), autoflush=False, autocommit=False)
    monkeypatch.setattr("app.core.database.SessionLocal", factory)
    monkeypatch.chdir(tmp_path)
    # Delete rules apply, as on PostgreSQL (SQLite needs to be asked).
    test_db.execute(text("PRAGMA foreign_keys = ON"))
    test_db.commit()

    def call(*args, password=PASSWORD, script=seed_showcase):
        monkeypatch.setenv("DEMO_PASSWORD", password)
        result = script.main(list(args))
        test_db.expire_all()
        return result

    yield call
    test_db.rollback()
    test_db.execute(text("PRAGMA foreign_keys = OFF"))
    test_db.commit()


@pytest.fixture(scope="module")
def seeded_copy(tmp_path_factory):
    """One seeded database, copied into each test that only reads it."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.User.metadata.create_all(engine)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("app.core.database.SessionLocal", sessionmaker(bind=engine, autoflush=False))
        patch.chdir(tmp_path_factory.mktemp("showcase"))
        assert seed_showcase.main(["seed", YES]) == 0
    yield engine
    engine.dispose()


@pytest.fixture
def seeded(seeded_copy, test_db):
    source = seeded_copy.raw_connection()
    target = test_db.get_bind().raw_connection()
    source.driver_connection.backup(target.driver_connection)
    source.close()
    target.close()
    return test_db


def count(db, model, *where):
    return db.scalar(select(func.count()).select_from(model).where(*where))


def snapshot(db):
    return {t.name: count(db, t) for t in models.User.metadata.sorted_tables}


def person(db, key):
    user = db.scalar(select(User).where(User.email == CANDIDATES[key]["cv"]["email"]))
    return user, db.scalar(select(models.Candidate).where(models.Candidate.user_id == user.id))


def sign_in(user):
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


# --- The data itself ---


def test_everything_is_marked_fictional():
    for email in seed_showcase.account_emails():
        assert email.endswith(DOMAIN)
    for org in ORGANIZATIONS.values():
        assert org["name"].endswith("(Demo)") and "ictional" in org["description"]
        assert org["phone"].startswith("01632 960") and DOMAIN in org["website"]
    for one in CANDIDATES.values():
        assert one["cv"]["phone"].startswith("07700 900")
    assert all(seed_showcase.FICTIONAL_JOB in seed_showcase.job_text(job) for job in JOBS.values())


def test_dates_are_in_a_believable_order():
    matched = {(k, job): day for k, p in CANDIDATES.items() for job, day in p["matches"]}
    for (key, job), day in matched.items():
        approved = max(d for _, result, d in CANDIDATES[key]["cvs"] if result == "approved")
        assert day <= JOBS[job]["day"] and day <= approved <= CANDIDATES[key]["day"], (key, job)
    for item in APPLICATIONS:
        assert item["day"] <= matched[item["candidate"], item["job"]], item["job"]
        days = [step[1] for step in item["tracking"]]
        assert days == sorted(days, reverse=True) and all(d <= item["day"] for d in days)
    for item in INTERVIEWS:
        assert any(a["candidate"] == item["candidate"] and a["job"] == item["job"] for a in APPLICATIONS)
    for _, _, key, asked, _, decided, revoked in SHARING:
        days = [d for d in (CANDIDATES[key]["day"], asked, decided, revoked) if d is not None]
        assert days == sorted(days, reverse=True)


# --- Refusals ---


def test_refusals_write_nothing(run, test_db, monkeypatch, capsys):
    from app.core.config import settings

    assert run("seed") == 2
    assert run(YES) == 2
    assert run("wipe", YES) == 2
    assert run("seed", YES, "--force") == 2
    monkeypatch.setattr(settings, "DATA_MODE", "live")
    assert run("seed", YES) == 2 and run("reset", YES, "--execute") == 2
    assert count(test_db, User) == 0


def test_stops_if_a_visitor_registered_an_address(run, test_db, capsys):
    test_db.add(User(email=CANDIDATES["amara"]["cv"]["email"], hashed_password="x", is_verified=False))
    test_db.commit()
    assert run("seed", YES) == 1
    assert "unverified account" in capsys.readouterr().out
    assert count(test_db, User) == 1
    assert run("reset", YES, "--execute") == 0
    assert count(test_db, User) == 1


def test_a_visitors_organisation_with_a_showcase_address_is_left_alone(run, test_db, capsys):
    org = Organization(name="Visitor Ltd", company_email=ORGANIZATIONS["harbourline"]["email"], is_verified=False)
    test_db.add(org)
    test_db.flush()
    test_db.add(
        models.JobDescription(organization_id=org.id, job_title="Visitor job", original_description="A visitor's job.")
    )
    test_db.commit()
    before = snapshot(test_db)
    assert run("seed", YES) == 1
    assert "organisation this command did not create" in capsys.readouterr().out
    assert run("reset", YES, "--execute") == 0
    assert snapshot(test_db) == before


def test_an_interrupted_record_is_reported_and_reset_repairs_it(run, test_db, capsys):
    assert run("seed", YES) == 0
    cv = test_db.scalar(select(models.CVDocument).where(models.CVDocument.processing_status == "processed"))
    cv.processing_status = "text_extracted"
    test_db.commit()
    assert run("check", YES) == 1
    assert run("seed", YES) == 1
    assert "interrupted" in capsys.readouterr().out
    assert run("reset", YES, "--execute") == 0
    assert run("seed", YES) == 0 and run("check", YES) == 0

    # Killed between a sharing request and its answer: no claim is left
    # behind, and seeding again skips it, so the check has to notice.
    access = test_db.scalar(
        select(models.CandidateOrganizationAccess).where(models.CandidateOrganizationAccess.access_status == "granted")
    )
    access.access_status = "pending"
    test_db.commit()
    assert run("seed", YES) == 0 and run("check", YES) == 1


def test_after_any_interruption_only_a_reset_continues(run, test_db, monkeypatch, capsys):
    def stop(self):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(seed_showcase.Seeder, "seed_invitations", stop)
        with pytest.raises(KeyboardInterrupt):
            run("seed", YES)
    before = snapshot(test_db)
    assert run("check", YES) == 1 and run("seed", YES) == 1
    assert "interrupted" in capsys.readouterr().out and snapshot(test_db) == before
    assert run("reset", YES, "--execute") == 0
    assert run("seed", YES) == 0 and run("check", YES) == 0


# --- Seed, repeat, reset ---


def test_seed_repeat_check_and_reset(run, test_db, tmp_path, capsys):
    from app.core import alerts
    from app.core.config import settings

    monitor, key = alerts.monitor, settings.OPENAI_API_KEY
    assert run("seed", YES, script=seed_demo) == 0  # the dataset production already has
    before = snapshot(test_db)

    assert run("seed", YES) == 0
    first = snapshot(test_db)
    assert run("check", YES) == 0
    assert seed_showcase.actual_counts(test_db) == seed_showcase.expected_counts()

    # Side effects: none.
    assert count(test_db, EmailOutbox) == 0 and count(test_db, AIUsageEvent) == 0
    assert alerts.monitor is monitor and settings.OPENAI_API_KEY == key

    assert run("seed", YES, password="another-long-password") == 0
    assert snapshot(test_db) == first
    output = capsys.readouterr().out
    assert "nothing changed" in output and PASSWORD not in output and "another-long" not in output

    assert run("reset", YES) == 0
    assert snapshot(test_db) == first  # shows only
    files = tmp_path / "storage" / "cvs"
    assert len(list(files.iterdir())) == sum(len(p["cvs"]) for p in CANDIDATES.values()) + 1
    assert run("reset", YES, "--execute") == 0
    after = snapshot(test_db)
    append_only = {"job_application_events", "candidate_access_audit_events", "audit_events"}
    assert {k: v for k, v in after.items() if k not in append_only} == {
        k: v for k, v in before.items() if k not in append_only
    }
    assert all(after[name] == first[name] for name in append_only)
    assert len(list(files.iterdir())) == 1  # the older demo's CV
    assert run("check", YES) == 1

    assert run("seed", YES) == 0 and run("check", YES) == 0


def test_the_employers_side_agrees_with_the_candidates(run, test_db, monkeypatch, capsys):
    """Added when the feature is switched on later, without changing what
    is there; the two sides tell the same story."""
    from app.core.config import settings
    from app.models import ApplicationTrackingEvent
    from app.models.employer_application import EmployerApplication, EmployerApplicationEvent

    assert run("seed", YES) == 0
    assert count(test_db, EmployerApplication) == 0
    earlier = count(test_db, ApplicationTrackingEvent)
    monkeypatch.setattr(settings, "EMPLOYER_APPLICATIONS_ENABLED", True)
    assert run("check", YES) == 1
    assert run("seed", YES) == 0 and run("check", YES) == 0
    assert count(test_db, ApplicationTrackingEvent) == earlier
    assert count(test_db, EmailOutbox) == 0 and count(test_db, AIUsageEvent) == 0
    rows = test_db.scalars(select(EmployerApplication)).all()
    assert len(rows) == len(seed_showcase.received_applications()) >= 10
    assert {"received", "reviewing", "interview", "offer", "not_selected"} >= {r.stage for r in rows}
    assert len({r.stage for r in rows}) >= 4
    same = {"interview": "interview", "offer": "offer", "rejected": "not_selected"}
    for row in rows:
        told = test_db.scalars(
            select(ApplicationTrackingEvent.stage)
            .where(
                ApplicationTrackingEvent.application_id == row.application_id, ApplicationTrackingEvent.stage != "note"
            )
            .order_by(ApplicationTrackingEvent.id.desc())
            .limit(1)
        ).one()
        assert same.get(told, row.stage) == row.stage
        when = test_db.scalars(
            select(EmployerApplicationEvent.occurred_at)
            .where(EmployerApplicationEvent.employer_application_id == row.id)
            .order_by(EmployerApplicationEvent.id)
        ).all()
        assert when == sorted(when)
    assert run("seed", YES) == 0
    assert "nothing changed" in capsys.readouterr().out.splitlines()[-1]


def test_a_reset_never_removes_other_peoples_records(run, test_db):
    assert run("seed", YES) == 0
    assert run("seed", YES, script=seed_demo) == 0
    alex = test_db.scalar(select(models.Candidate).where(models.Candidate.full_name == "Alex Synthetic"))
    alex_id, user_id = alex.id, alex.user_id
    job = test_db.scalar(select(models.JobDescription).where(models.JobDescription.job_title == "Product Designer"))
    job_id, org_id = job.id, job.organization_id
    test_db.add(models.SavedJob(candidate_id=alex_id, job_description_id=job_id))
    leila = test_db.scalar(select(User).where(User.email == STAFF["leila"][1])).id
    test_db.add(
        models.CandidateOrganizationAccess(
            candidate_id=alex_id, organization_id=org_id, requested_by_user_id=leila, access_status="granted"
        )
    )
    test_db.commit()

    assert run("reset", YES, "--execute") == 0
    assert count(test_db, models.SavedJob, models.SavedJob.candidate_id == alex_id) == 1
    assert test_db.get(models.JobDescription, job_id).visibility_status == "archived"
    assert test_db.get(User, user_id) and test_db.get(User, leila)
    assert test_db.scalars(select(Organization.id).where(Organization.name.endswith("(Demo)"))).all() == [org_id]

    # Seeding again uses what was kept.
    assert run("seed", YES) == 0 and run("check", YES) == 0
    assert test_db.get(models.JobDescription, job_id).visibility_status == "published"
    assert count(test_db, Organization, Organization.name.endswith("(Demo)")) == 3


def test_a_reset_keeps_a_new_recruiters_jobs(run, test_db):
    """Someone who joined a showcase organisation owns what they posted there."""
    assert run("seed", YES) == 0
    org = test_db.scalar(select(Organization).where(Organization.name.startswith("Copperfinch")))
    joiner = User(email="joiner@example.com", hashed_password="x", is_verified=True)
    test_db.add(joiner)
    test_db.flush()
    test_db.add(
        OrganizationMembership(user_id=joiner.id, organization_id=org.id, role="recruiter", membership_status="active")
    )
    posted = models.JobDescription(
        organization_id=org.id,
        job_title="Shop Assistant",
        original_description="Posted by the new recruiter.",
        source="employer",
        visibility_status="published",
    )
    test_db.add(posted)
    test_db.commit()
    org_id, posted_id, joiner_id = org.id, posted.id, joiner.id

    assert run("reset", YES, "--execute") == 0
    left = test_db.scalars(select(models.JobDescription)).all()
    assert [(job.id, job.visibility_status) for job in left] == [(posted_id, "published")]
    assert test_db.get(User, joiner_id) and test_db.get(Organization, org_id)


def test_reset_respects_a_legal_hold(run, test_db):
    assert run("seed", YES) == 0
    amara, _ = person(test_db, "amara")
    test_db.add(
        models.LegalHold(
            user_id=amara.id, user_id_snapshot=amara.id, reason="test", placed_at=datetime.now(timezone.utc)
        )
    )
    test_db.commit()
    before = snapshot(test_db)
    assert run("reset", YES, "--execute") == 1
    assert snapshot(test_db) == before


# --- What people see ---


def test_records_are_believable_and_consistent(seeded):
    test_db = seeded
    cvs = test_db.scalars(select(models.CVDocument)).all()
    assert Counter((cv.processing_status, cv.review_status) for cv in cvs) == {
        ("processed", "approved"): 6,
        ("processed", "pending_review"): 2,
        ("failed", "pending_review"): 2,
        ("extraction_failed", "pending_review"): 1,
    }
    # Nothing is left claimed or unfinished for recovery to send to the AI.
    assert all(cv.processing_token is None for cv in cvs)
    # Every extracted value really is in the CV file the parser read.
    reviews = [cv.extracted_data[ai_safety.REVIEW_KEY] for cv in cvs if cv.extracted_data]
    assert len(reviews) == 8 and not any(review["values_not_found"] for review in reviews), reviews
    jobs = test_db.scalars(select(models.JobDescription)).all()
    assert {j.source for j in jobs} == {"synthetic"}
    assert Counter(j.visibility_status for j in jobs) == {"published": 13, "draft": 1, "archived": 1}

    now = datetime.now(timezone.utc)
    for model, column in (
        (models.JobApplicationEvent, "occurred_at"),
        (models.CandidateJobMatch, "created_at"),
        (models.CVDocument, "created_at"),
        (models.CandidateAccessAuditEvent, "occurred_at"),
    ):
        dates = [insights._aware(d) for d in test_db.scalars(select(getattr(model, column)).order_by(model.id))]
        assert max(dates) <= now and min(dates) < now - timedelta(days=14)
        if model is models.JobApplicationEvent:
            for app_id in test_db.scalars(select(models.JobApplication.id)):
                history = select(model.occurred_at).where(model.application_id == app_id).order_by(model.id)
                own = list(test_db.scalars(history))
                assert own == sorted(own)
    # The security log is never back-dated.
    assert all(insights._aware(d) > now - timedelta(minutes=10) for d in test_db.scalars(select(AuditEvent.created_at)))

    _, candidate = person(test_db, "amara")
    scores = {job.job_title: match.match_score for match, job in insights.latest_matches(test_db, candidate)}
    assert scores["Senior Backend Engineer"] >= 90 > scores["Operations Data Analyst"]
    _, nurse = person(test_db, "callum")
    scores = {job.job_title: match.match_score for match, job in insights.latest_matches(test_db, nurse)}
    assert scores["Registered Nurse, Community Care"] >= 90
    assert scores["Digital Marketing Manager"] < 25


def test_dashboards_agree_with_the_records(seeded, client):
    test_db = seeded
    percents = set()
    for key, data in CANDIDATES.items():
        user, _ = person(test_db, key)
        head = sign_in(user)
        body = client.get("/api/v1/me/dashboard", headers=head).json()
        own = [a for a in APPLICATIONS if a["candidate"] == key]
        assert body["cvs"]["total"] == len(data["cvs"])
        assert body["jobs"]["matched"] == len(data["matches"])
        assert body["jobs"]["saved"] == len(data["saved"])
        assert body["applications"]["total"] == len(own)
        assert body["interview_preparations"] == sum(1 for i in INTERVIEWS if i["candidate"] == key)
        stages = Counter(
            [s[0] for s in a["tracking"] if s[0] != "note"][-1]
            for a in own
            if any(s[0] != "note" for s in a["tracking"])
        )
        assert {s["key"]: s["count"] for s in body["applications"]["by_stage"] if s["count"]} == dict(stages)
        assert len(client.get("/api/v1/job-applications", headers=head).json()) == len(own)
        percents.add(body["profile_completeness"])
    assert len(percents) >= 5 and max(percents) == 100 and min(percents) < 50, percents


def test_organisations_stay_separate(seeded, client):
    test_db = seeded
    orgs = {
        k: test_db.scalar(select(Organization.id).where(Organization.name == o["name"]))
        for k, o in ORGANIZATIONS.items()
    }
    for key, (_, email, home, _role) in STAFF.items():
        head = sign_in(test_db.scalar(select(User).where(User.email == email)))
        for org, org_id in orgs.items():
            response = client.get(f"/api/v1/organizations/{org_id}/insights", headers=head)
            assert response.status_code == (200 if org == home else 403), (key, org)
            if org == home:
                body = response.json()
                assert body["jobs"]["published"] == sum(
                    1 for j in JOBS.values() if j["org"] == org and j.get("status", "published") == "published"
                )
                wanted = Counter(s[4] for s in SHARING if s[0] == org)
                assert {k: v for k, v in body["candidate_access"].items() if v} == dict(wanted)
                assert body["activity"]
    # A candidate cannot open another candidate's application.
    amara, _ = person(test_db, "amara")
    tomasz, candidate = person(test_db, "tomasz")
    theirs = test_db.scalar(select(models.JobApplication.id).where(models.JobApplication.candidate_id == candidate.id))
    assert client.get(f"/api/v1/job-applications/{theirs}", headers=sign_in(tomasz)).status_code == 200
    assert client.get(f"/api/v1/job-applications/{theirs}", headers=sign_in(amara)).status_code == 404
    assert count(test_db, OrganizationMembership) == len(STAFF)
