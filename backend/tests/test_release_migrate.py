"""The Fly.io release step migrates only an approved revision, on a
direct connection; database URLs from hosting providers are usable."""

import pytest

from app.core.config import Settings, settings
from app.core.database import connect_args_for
from scripts import release_migrate
from scripts.release_migrate import ReleaseRefused, decide

KNOWN = {"a1", "b2", "c3"}


def test_up_to_date_needs_no_approval():
    assert decide("c3", "c3", None, KNOWN) == "up_to_date"


def test_behind_without_approval_is_refused():
    with pytest.raises(ReleaseRefused, match="MIGRATION_APPROVED_REVISION=c3"):
        decide("b2", "c3", None, KNOWN)
    with pytest.raises(ReleaseRefused, match="empty schema"):
        decide(None, "c3", "", KNOWN)


def test_approval_must_name_exactly_this_head():
    with pytest.raises(ReleaseRefused, match="migrates to c3"):
        decide("b2", "c3", "b2", KNOWN)
    assert decide("b2", "c3", " c3 ", KNOWN) == "migrate"
    assert decide(None, "c3", "c3", KNOWN) == "migrate"


def test_a_database_ahead_of_the_image_is_refused_even_if_approved():
    with pytest.raises(ReleaseRefused, match="unknown to this image"):
        decide("z9", "c3", "c3", KNOWN)


def test_migrations_need_a_direct_owner_url(monkeypatch):
    monkeypatch.setattr(settings, "ALEMBIC_DATABASE_URL", None)
    with pytest.raises(ReleaseRefused, match="not set"):
        release_migrate.migration_url()
    monkeypatch.setattr(
        settings,
        "ALEMBIC_DATABASE_URL",
        "postgresql+psycopg://u:p@ep-x-pooler.eu-west-2.aws.neon.tech/db?sslmode=require",
    )
    with pytest.raises(ReleaseRefused, match="pooled") as refused:
        release_migrate.migration_url()
    assert "u:p" not in str(refused.value)  # never echoes credentials
    direct = "postgresql+psycopg://u:p@ep-x.eu-west-2.aws.neon.tech/db?sslmode=require"
    monkeypatch.setattr(settings, "ALEMBIC_DATABASE_URL", direct)
    assert release_migrate.migration_url() == direct


def test_the_image_has_exactly_one_head():
    assert release_migrate.head_revision(release_migrate.alembic_config())


def test_refused_release_prints_no_connection_details(monkeypatch, capsys):
    monkeypatch.setattr(
        settings, "ALEMBIC_DATABASE_URL", "postgresql+psycopg://owner:secret-pw@ep-x-pooler.eu-west-2.aws.neon.tech/db"
    )
    assert release_migrate.main() == 1
    out = capsys.readouterr().out
    assert "release refused" in out and "secret-pw" not in out and "owner" not in out


@pytest.mark.parametrize(
    "given",
    [
        "postgresql://u:p@host.neon.tech/db?sslmode=require&channel_binding=require",
        "postgres://u:p@host.neon.tech/db?sslmode=require&channel_binding=require",
    ],
)
def test_provider_urls_use_the_installed_driver(given):
    loaded = Settings(DATABASE_URL=given, ALEMBIC_DATABASE_URL=given, JWT_SECRET_KEY="x" * 40, _env_file=None)
    expected = "postgresql+psycopg://u:p@host.neon.tech/db?sslmode=require&channel_binding=require"
    assert loaded.DATABASE_URL == expected
    assert loaded.ALEMBIC_DATABASE_URL == expected


def test_other_urls_are_unchanged():
    for url in ("postgresql+psycopg://u:p@127.0.0.1:5436/dev", "sqlite://"):
        assert Settings(DATABASE_URL=url, JWT_SECRET_KEY="x" * 40, _env_file=None).DATABASE_URL == url


def test_automatic_prepared_statements_are_off_only_for_pooled_hosts():
    assert connect_args_for("postgresql+psycopg://u:p@ep-x-pooler.eu-west-2.aws.neon.tech/db") == {
        "prepare_threshold": None
    }
    assert connect_args_for("postgresql+psycopg://u:p@ep-x.eu-west-2.aws.neon.tech/db") == {}
    assert connect_args_for("postgresql+psycopg://u:p@127.0.0.1:5436/dev") == {}


def test_entrypoint_gives_the_app_user_its_own_home():
    """setpriv keeps HOME=/root, which the app user cannot read; libpq then
    fails every TLS connection on $HOME/.postgresql/postgresql.crt
    ("Permission denied"). The entrypoint must set HOME first, without
    clearing the environment (that would drop the Fly secrets)."""
    from pathlib import Path

    script = (Path(__file__).resolve().parents[2] / "deploy" / "entrypoint.sh").read_text(encoding="utf-8")
    sets_home = script.index('HOME="$(getent passwd careeros | cut -d: -f6)"')
    assert "export HOME" in script[sets_home:]
    assert sets_home < script.index("as_app python") < script.rindex("exec setpriv")
    assert "--reset-env" not in script and "sslmode" not in script
