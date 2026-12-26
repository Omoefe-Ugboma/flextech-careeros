"""Demonstration mode and the real-candidate-data release controls
(app/core/release_controls.py). Every value here is synthetic."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

import app.api.candidates as candidates_api
import app.services.cv.processing as cv_processing
from app.core import release_controls
from app.core.config import ConfigurationError, JWT_SECRET_MIN_LENGTH, load_settings, settings
from app.models import AuditEvent, CVDocument

from test_config import isolated_env  # noqa: F401  (fixture)

URL = "postgresql+psycopg://user:db-secret-value@127.0.0.1:5436/db"
STRONG = "s" * JWT_SECRET_MIN_LENGTH
NOTICE = {"PRIVACY_NOTICE_URL": "https://example.com/privacy", "PRIVACY_NOTICE_VERSION": "2027-01"}


def build(**values):
    return load_settings(_env_file=None, DATABASE_URL=URL, **values)


# --- Settings --------------------------------------------------------------------------


def test_real_data_is_not_approved_for_release():
    """Changing this is a reviewed release decision, never a test fix."""
    assert release_controls.REAL_DATA_RELEASE_APPROVED is False


def test_demo_is_the_default_everywhere(isolated_env):
    assert build(APP_ENV="development", JWT_SECRET_KEY=STRONG).DATA_MODE == "demo"
    assert build(APP_ENV="production", JWT_SECRET_KEY=STRONG, COOKIE_SECURE=True).DATA_MODE == "demo"


@pytest.mark.parametrize("env", ["development", "production"])
def test_live_mode_is_refused_outside_test_until_approved(isolated_env, env):
    with pytest.raises(ConfigurationError) as caught:
        build(APP_ENV=env, JWT_SECRET_KEY=STRONG, COOKIE_SECURE=True, DATA_MODE="live", **NOTICE)
    assert "real candidate data has not been approved" in str(caught.value)


def test_live_mode_needs_the_privacy_notice_even_in_test(isolated_env):
    with pytest.raises(ConfigurationError) as caught:
        build(APP_ENV="test", JWT_SECRET_KEY=STRONG, DATA_MODE="live")
    assert "PRIVACY_NOTICE_URL and PRIVACY_NOTICE_VERSION" in str(caught.value)


def test_approved_live_mode_needs_an_https_notice(monkeypatch, isolated_env):
    monkeypatch.setattr(release_controls, "REAL_DATA_RELEASE_APPROVED", True)
    with pytest.raises(ConfigurationError) as caught:
        build(APP_ENV="production", JWT_SECRET_KEY=STRONG, COOKIE_SECURE=True, DATA_MODE="live",
              PRIVACY_NOTICE_URL="http://example.com/privacy", PRIVACY_NOTICE_VERSION="1")  # fmt: skip
    assert "https://" in str(caught.value)


def test_approved_live_mode_needs_every_protection(monkeypatch, isolated_env):
    monkeypatch.setattr(release_controls, "REAL_DATA_RELEASE_APPROVED", True)
    monkeypatch.setattr(release_controls, "RETENTION_POLICY_APPROVED", True)
    live = dict(APP_ENV="production", JWT_SECRET_KEY=STRONG, COOKIE_SECURE=True, DATA_MODE="live", **NOTICE)
    factor = dict(ADMIN_SECOND_FACTOR_REQUIRED=True, SECOND_FACTOR_KEY="k" * JWT_SECRET_MIN_LENGTH)
    with pytest.raises(ConfigurationError, match="ADMIN_SECOND_FACTOR_REQUIRED=true"):
        build(**live, ACCOUNT_PURGE_ENABLED=True)
    with pytest.raises(ConfigurationError, match="ACCOUNT_PURGE_ENABLED=true"):
        build(**live, **factor)
    assert build(**live, **factor, ACCOUNT_PURGE_ENABLED=True).DATA_MODE == "live"


def test_the_retention_policy_is_not_approved():
    """Changing this is a reviewed release decision, never a test fix."""
    assert release_controls.RETENTION_POLICY_APPROVED is False


@pytest.mark.parametrize("env", ["development", "production"])
def test_the_purge_is_refused_outside_test_until_the_policy_is_approved(monkeypatch, isolated_env, env):
    values = dict(APP_ENV=env, JWT_SECRET_KEY=STRONG, COOKIE_SECURE=True, ACCOUNT_PURGE_ENABLED=True)
    with pytest.raises(ConfigurationError, match="until the retention policy is approved"):
        build(**values)
    monkeypatch.setattr(release_controls, "RETENTION_POLICY_APPROVED", True)
    assert build(**values).ACCOUNT_PURGE_ENABLED is True


def test_second_factor_settings_need_a_strong_key(isolated_env):
    base = dict(APP_ENV="test", JWT_SECRET_KEY=STRONG)
    with pytest.raises(ConfigurationError, match="needs SECOND_FACTOR_KEY"):
        build(**base, ADMIN_SECOND_FACTOR_REQUIRED=True)
    with pytest.raises(ConfigurationError) as caught:
        build(**base, SECOND_FACTOR_KEY="short-key-value")
    assert "SECOND_FACTOR_KEY must be at least" in str(caught.value)
    assert "short-key-value" not in str(caught.value)
    assert build(**base, SECOND_FACTOR_KEY="").SECOND_FACTOR_KEY is None


def test_everything_new_is_off_by_default(isolated_env):
    made = build(APP_ENV="production", JWT_SECRET_KEY=STRONG, COOKIE_SECURE=True)
    assert (made.REGISTRATION_MODE, made.CV_QUEUE_ENABLED, made.ACCOUNT_PURGE_ENABLED) == ("open", False, False)
    assert (made.ADMIN_SECOND_FACTOR_REQUIRED, made.SECOND_FACTOR_KEY) == (False, None)


def test_unknown_mode_is_refused(isolated_env):
    with pytest.raises(ConfigurationError):
        build(APP_ENV="test", JWT_SECRET_KEY=STRONG, DATA_MODE="real")


def test_release_conditions_name_their_tracking_place():
    ids = [condition[0] for condition in release_controls.RELEASE_CONDITIONS]
    assert len(ids) == len(set(ids)) and {"S-1", "S-2", "G-1", "N-1"} <= set(ids)
    assert all(text and where for _, text, where in release_controls.RELEASE_CONDITIONS)


# --- Public configuration ------------------------------------------------------------


def test_public_config_in_demo_mode(client):
    assert client.get("/api/v1/config").json() == {
        "data_mode": "demo",
        "cv_upload_acknowledgement": "synthetic_data",
        "privacy_notice": None,
        "registration": "open",
        "employer_applications": False,
        "demo_personas": [],
    }


def test_public_config_in_live_mode(client, monkeypatch):
    live(monkeypatch)
    monkeypatch.setattr(settings, "DEMO_LOGIN_ENABLED", True)  # has no effect with real data
    assert client.get("/api/v1/config").json() == {
        "data_mode": "live",
        "cv_upload_acknowledgement": "privacy_notice:2027-01",
        "privacy_notice": {"url": "https://example.com/privacy", "version": "2027-01"},
        "registration": "open",
        "employer_applications": False,
        "demo_personas": [],
    }


# --- The upload gate (direct API requests) ---------------------------------------


def live(monkeypatch):
    monkeypatch.setattr(settings, "DATA_MODE", "live")
    monkeypatch.setattr(settings, "PRIVACY_NOTICE_URL", NOTICE["PRIVACY_NOTICE_URL"])
    monkeypatch.setattr(settings, "PRIVACY_NOTICE_VERSION", NOTICE["PRIVACY_NOTICE_VERSION"])


@pytest.fixture
def uploader(client, authenticated_client, monkeypatch, tmp_path):
    _, headers = authenticated_client()
    candidate_id = client.post(
        "/api/v1/candidates", json={"full_name": "Synthetic Uploader", "email": "uploader@example.com"}, headers=headers
    ).json()["id"]
    saved = []

    def fake_save(file):
        path = tmp_path / "synthetic.pdf"
        path.write_bytes(b"%PDF-1.4 synthetic")
        saved.append(path)
        return {"original_filename": "synthetic.pdf", "stored_filename": "s.pdf", "file_path": str(path),
                "file_type": "pdf", "file_size": 18}  # fmt: skip

    monkeypatch.setattr(candidates_api, "save_cv_file", fake_save)
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda path: "Synthetic CV")
    monkeypatch.setattr(
        cv_processing, "extract_candidate_information", lambda text: SimpleNamespace(model_dump=lambda mode: {})
    )

    def upload(acknowledgement=None):
        data = {} if acknowledgement is None else {"data_acknowledgement": acknowledgement}
        return client.post(
            f"/api/v1/candidates/{candidate_id}/cv",
            data=data,
            files={"file": ("synthetic.pdf", b"%PDF-1.4 synthetic", "application/pdf")},
            headers=headers,
        )

    def accept_notice():
        body = {"version": NOTICE["PRIVACY_NOTICE_VERSION"]}
        assert client.post("/api/v1/account/privacy-notice", json=body, headers=headers).status_code == 204

    return SimpleNamespace(upload=upload, saved=saved, accept_notice=accept_notice)


@pytest.mark.parametrize("value", [None, "", "yes", "privacy_notice:2027-01", "SYNTHETIC_DATA"])
def test_demo_mode_refuses_an_upload_without_the_synthetic_acknowledgement(uploader, test_db, value):
    response = uploader.upload(value)
    assert response.status_code == 422
    assert "synthetic data only" in response.json()["detail"]
    assert uploader.saved == []  # refused before the file is stored
    assert test_db.scalar(select(CVDocument)) is None


def test_demo_mode_accepts_the_synthetic_acknowledgement_and_audits_it(uploader, test_db):
    response = uploader.upload("synthetic_data")
    assert response.status_code == 201
    event = test_db.scalar(select(AuditEvent).where(AuditEvent.action == "cv.upload_acknowledged"))
    assert event.details == {
        "cv_document_id": response.json()["id"],
        "data_mode": "demo",
        "acknowledgement": "synthetic_data",
    }


@pytest.mark.parametrize("value", [None, "synthetic_data", "privacy_notice:2026-01", "privacy_notice:"])
def test_live_mode_requires_the_current_privacy_notice_version(uploader, monkeypatch, test_db, value):
    live(monkeypatch)
    uploader.accept_notice()
    response = uploader.upload(value)
    assert response.status_code == 422
    assert "privacy notice" in response.json()["detail"]
    assert uploader.saved == []


def test_live_mode_accepts_the_current_notice_and_audits_the_version(uploader, monkeypatch, test_db):
    live(monkeypatch)
    assert uploader.upload("privacy_notice:2027-01").json()["code"] == "privacy_notice_due"
    uploader.accept_notice()
    response = uploader.upload("privacy_notice:2027-01")
    assert response.status_code == 201
    event = test_db.scalar(select(AuditEvent).where(AuditEvent.action == "cv.upload_acknowledged"))
    assert event.details["acknowledgement"] == "privacy_notice:2027-01"
    assert event.details["data_mode"] == "live"
