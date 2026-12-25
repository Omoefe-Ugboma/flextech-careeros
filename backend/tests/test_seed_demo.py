"""scripts/seed_demo.py: refusals, first run and idempotent re-run."""

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.models import Candidate, CVDocument, JobDescription
from app.models.user import User
from app.services.auth.password import verify_password
from scripts import seed_demo


def run(monkeypatch, tmp_path, test_db, *args, password="a-long-demo-password"):
    factory = sessionmaker(bind=test_db.get_bind(), autoflush=False, autocommit=False)
    monkeypatch.setattr("app.core.database.SessionLocal", factory)
    monkeypatch.chdir(tmp_path)  # the CV file is written under storage/cvs here
    if password is None:
        monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("DEMO_PASSWORD", password)
    return seed_demo.main(list(args))


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_refuses_without_confirmation(monkeypatch, tmp_path, test_db):
    assert run(monkeypatch, tmp_path, test_db) == 2
    assert count(test_db, User) == 0


def test_refuses_weak_or_missing_password(monkeypatch, tmp_path, test_db):
    assert run(monkeypatch, tmp_path, test_db, "--synthetic-data-only", password="short") == 2
    assert run(monkeypatch, tmp_path, test_db, "--synthetic-data-only", password=None) == 2
    assert count(test_db, User) == 0


def test_seeds_once_and_never_prints_the_password(monkeypatch, tmp_path, test_db, capsys):
    assert run(monkeypatch, tmp_path, test_db, "--synthetic-data-only") == 0
    assert run(monkeypatch, tmp_path, test_db, "--synthetic-data-only", password="a-different-password") == 0
    output = capsys.readouterr().out
    assert "a-long-demo-password" not in output and "a-different-password" not in output
    assert "nothing changed" in output

    test_db.expire_all()
    assert count(test_db, User) == 2
    assert count(test_db, Candidate) == 1
    profile = test_db.query(Candidate).one()
    assert profile.full_name == "Alex Synthetic"
    assert profile.location == "Manchester, UK"
    assert profile.professional_headline == "Backend Python Engineer"
    assert profile.professional_summary
    assert count(test_db, CVDocument) == 1
    jobs = test_db.scalars(select(JobDescription)).all()
    assert len(jobs) == 4
    assert {j.visibility_status for j in jobs} == {"published"}
    assert all(j.extracted_data and j.processing_status == "processed" for j in jobs)

    # The first password stays: a re-run never resets accounts.
    seeker = test_db.scalar(select(User).where(User.email == seed_demo.CANDIDATE_EMAIL))
    assert seeker.is_verified
    assert verify_password("a-long-demo-password", seeker.hashed_password)
    # The employer's is random: DEMO_PASSWORD opens one account only.
    employer = test_db.scalar(select(User).where(User.email == seed_demo.EMPLOYER_EMAIL))
    assert not verify_password("a-long-demo-password", employer.hashed_password)

    cv = test_db.scalar(select(CVDocument))
    assert cv.review_status == "approved" and cv.approved_data["full_name"] == "Alex Synthetic"
    assert (tmp_path / cv.file_path).is_file()
