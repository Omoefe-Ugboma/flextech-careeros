"""Personal data export (Feature C): own data only, no secrets, no staff
names, CV files included only from storage, rate limited and audited."""

import io
import json
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import CVDocument
from app.models.audit_event import AuditEvent
from app.models.user import User
from app.services import account_export
from app.services.auth.token import create_access_token

from test_consent_and_insights import ask, world  # noqa: F401  (fixture)

EXPORT = "/api/v1/account/export"


@pytest.fixture
def stored_cv(world, tmp_path, monkeypatch):
    """Cal's CV, with the file in (a temporary) CV storage."""
    monkeypatch.chdir(tmp_path)
    folder = Path("storage/cvs")
    folder.mkdir(parents=True)
    (folder / "cal.pdf").write_bytes(b"%PDF-1.4 synthetic CV for Cal")
    db = world["test_db"]
    cv = CVDocument(
        candidate_id=world["cal_id"],
        original_filename="Cal CV.pdf",
        stored_filename="cal.pdf",
        file_path=str(folder / "cal.pdf"),
        file_type="pdf",
        file_size=30,
        extracted_text="Cal Candidate. SQL, Python.",
        extracted_data={"skills": ["SQL"]},
        approved_data={"skills": ["SQL"]},
        review_status="approved",
        processing_status="processed",
        processing_token="secret-processing-token",
    )
    db.add(cv)
    db.commit()
    return cv


def export(client, headers):
    r = client.get(EXPORT, headers=headers)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["cache-control"] == "no-store"
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    return archive, json.loads(archive.read("data.json"))


def test_candidate_export_holds_their_data_and_files(client, world, stored_cv):
    ask(client, world, "rex", "cal@example.com")
    archive, data = export(client, world["cal"])
    assert data["account"]["email"] == "cal@example.com"
    assert data["roles"] == ["job_seeker"]
    assert data["candidate_profile"]["professional_headline"] == "Data analyst"
    [cv] = data["cv_documents"]
    assert cv["extracted_text"].startswith("Cal Candidate") and cv["approved_data"] == {"skills": ["SQL"]}
    assert archive.read(cv["file_in_archive"]) == b"%PDF-1.4 synthetic CV for Cal"
    assert [s["organization_name"] for s in data["sharing"]] == ["Acme"]
    assert [e["event_type"] for e in data["consent_history"]] == ["requested"]
    assert "README.txt" in archive.namelist()


def test_export_never_contains_secrets_or_staff_identities(client, world, stored_cv):
    ask(client, world, "rex", "cal@example.com")
    archive, data = export(client, world["cal"])
    text = archive.read("data.json").decode()
    for forbidden in ("hashed_password", "processing_token", "secret-processing-token", "file_path", "stored_filename"):
        assert forbidden not in text
    assert "Rex" not in text and "rex@acme" not in text
    assert "requested_by_user_id" not in data["sharing"][0]


def test_export_holds_nothing_of_another_candidate(client, world, stored_cv):
    archive, data = export(client, world["dee"])
    text = archive.read("data.json").decode()
    assert data["account"]["email"] == "dee@example.com"
    assert data["cv_documents"] == []
    assert "Cal" not in text and "cal@example.com" not in text
    assert not [n for n in archive.namelist() if n.startswith("cv-files/")]


def test_cv_file_outside_storage_is_not_included(client, world, stored_cv):
    db = world["test_db"]
    stored_cv.file_path = "../../etc/passwd"
    db.commit()
    archive, data = export(client, world["cal"])
    assert data["cv_documents"][0]["file_in_archive"] is None
    assert not [n for n in archive.namelist() if n.startswith("cv-files/")]


def test_staff_member_export_has_memberships_and_no_candidate_section(client, world):
    _, data = export(client, world["ada"])
    assert data["candidate_profile"] is None
    assert [(m["organization_name"], m["role"]) for m in data["organisation_memberships"]] == [
        ("Acme", "company_admin")
    ]


def test_export_is_audited_with_counts_only(client, world, stored_cv):
    export(client, world["cal"])
    db = world["test_db"]
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "user.data_exported")).all()
    cal = db.scalar(select(User).where(User.email == "cal@example.com"))
    assert event.actor_user_id == event.subject_user_id == cal.id
    assert event.details == {"files": 1, "applications": 0, "cv_documents": 1}


def test_export_is_rate_limited(client, world):
    for _ in range(account_export.EXPORTS_PER_HOUR):
        assert client.get(EXPORT, headers=world["dee"]).status_code == 200
    refused = client.get(EXPORT, headers=world["dee"])
    assert refused.status_code == 429 and refused.headers["retry-after"] == "3600"
    # Other people are unaffected.
    assert client.get(EXPORT, headers=world["cal"]).status_code == 200


def test_export_needs_a_signed_in_active_user(client, world):
    assert client.get(EXPORT).status_code == 401
    db = world["test_db"]
    dee = db.scalar(select(User).where(User.email == "dee@example.com"))
    dee.is_active = False
    db.commit()
    assert client.get(EXPORT, headers={"Authorization": f"Bearer {create_access_token(dee.id)}"}).status_code in (
        401,
        403,
    )
