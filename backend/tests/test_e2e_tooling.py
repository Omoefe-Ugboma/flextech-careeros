"""Safety of the browser-suite tooling: it must refuse anything that is
not a throwaway *_e2e test database."""

import subprocess
import sys
from pathlib import Path

import pytest

from app.core.config import settings
from scripts import seed_e2e

BACKEND = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("env", "url", "password", "message"),
    [
        ("production", "postgresql+psycopg://u:p@localhost/careeros_e2e", "x" * 16, "APP_ENV must be 'test'"),
        ("development", "postgresql+psycopg://u:p@localhost/careeros_e2e", "x" * 16, "APP_ENV must be 'test'"),
        ("test", "postgresql+psycopg://u:p@localhost/careeros_rebuild_dev", "x" * 16, "must end in '_e2e'"),
        ("test", "postgresql+psycopg://u:p@localhost/careeros_rebuild_test", "x" * 16, "must end in '_e2e'"),
        ("test", "postgresql+psycopg://u:p@localhost/careeros_e2e", "short", "E2E_PASSWORD"),
    ],
)
def test_seed_refuses_non_test_targets(monkeypatch, capsys, env, url, password, message):
    monkeypatch.setattr(settings, "APP_ENV", env)
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    monkeypatch.setenv("E2E_PASSWORD", password)
    assert seed_e2e.main() == 2
    assert message in capsys.readouterr().out


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("", "set E2E_DATABASE_URL"),
        ("sqlite:///x_e2e", "must be PostgreSQL"),
        ("postgresql+psycopg://u:p@localhost/careeros_rebuild_test", "ending in '_e2e'"),
        ("postgresql+psycopg://u:p@ep-x.eu-west-2.aws.neon.tech/neondb_e2e", "hosted service"),
    ],
)
def test_server_refuses_non_test_databases(url, message):
    result = subprocess.run(
        [sys.executable, "scripts/e2e_server.py"],
        cwd=BACKEND,
        env={"E2E_DATABASE_URL": url, "E2E_PASSWORD": "x" * 16, "SYSTEMROOT": "C:\\Windows", "PATH": ""},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 2
    assert message in result.stderr


def test_seed_text_is_readable_by_the_fake_ai():
    from app.integrations.fake_ai import _cv

    from app.schemas.cv_extraction import CVExtraction

    parsed = _cv(seed_e2e.cv_document_text(seed_e2e.CASEY_CV), CVExtraction)
    assert parsed.skills == seed_e2e.CASEY_CV["skills"]
    assert parsed.work_experience[0].company == "Example Widgets Ltd"
