"""Connection strings copied into a secret can carry whitespace; libpq
then refuses e.g. channel_binding="require " (HTTP 500 on every login).
Settings trims only surrounding whitespace, for the app's and the
migrations' URLs, and changes nothing else."""

import pytest
from sqlalchemy import make_url

from app.core.config import Settings, settings, trim_url_whitespace
from app.core.database import connect_args_for
from scripts import release_migrate

# Synthetic values only. The password exercises percent-encoding.
PASSWORD_ENCODED = "p%40ss%2Fw%3Ard%20x"
PASSWORD = "p@ss/w:rd x"
POOLED = f"postgresql://app_user:{PASSWORD_ENCODED}@ep-test-123-pooler.eu-west-2.aws.neon.tech/neondb"
DIRECT = f"postgresql://owner:{PASSWORD_ENCODED}@ep-test-123.eu-west-2.aws.neon.tech/neondb"
QUERY = "sslmode=require&channel_binding=require"


def load(**urls) -> Settings:
    return Settings(JWT_SECRET_KEY="x" * 40, _env_file=None, **urls)


@pytest.mark.parametrize(
    "dirty",
    [
        f"{POOLED}?{QUERY} ",
        f"{POOLED}?{QUERY}\r\n",
        f"{POOLED}?{QUERY}\t",
        f"  {POOLED}?{QUERY}",
        f"{POOLED}?{QUERY}%20",
        f"{POOLED}?sslmode=require &channel_binding= require",
    ],
)
def test_whitespace_around_values_is_removed(dirty):
    url = make_url(load(DATABASE_URL=dirty).DATABASE_URL)
    assert url.drivername == "postgresql+psycopg"
    assert dict(url.query) == {"sslmode": "require", "channel_binding": "require"}


def test_a_clean_url_is_unchanged_apart_from_the_driver():
    clean = f"{POOLED}?{QUERY}"
    assert trim_url_whitespace(clean) == clean
    assert load(DATABASE_URL=clean).DATABASE_URL == "postgresql+psycopg://" + clean[len("postgresql://") :]


def test_credentials_host_and_encoding_are_preserved():
    url = make_url(load(DATABASE_URL=f"{POOLED}?{QUERY} ").DATABASE_URL)
    assert (url.username, url.password, url.host, url.database) == (
        "app_user",
        PASSWORD,
        "ep-test-123-pooler.eu-west-2.aws.neon.tech",
        "neondb",
    )
    assert PASSWORD_ENCODED in load(DATABASE_URL=f"{POOLED}?{QUERY} ").DATABASE_URL


def test_other_parameters_are_kept_in_order_with_their_encoding():
    dirty = f"{POOLED}?sslmode=require&options=-c%20search_path%3Dpublic&application_name=careeros &channel_binding=require "
    assert trim_url_whitespace(dirty) == (
        f"{POOLED}?sslmode=require&options=-c%20search_path%3Dpublic&application_name=careeros&channel_binding=require"
    )


@pytest.mark.parametrize("value", ["requir", "REQUIRE", "require-it", "re quire", "prefer", "disable"])
def test_wrong_values_are_not_turned_into_valid_ones(value):
    loaded = load(DATABASE_URL=f"{POOLED}?sslmode=require&channel_binding={value} ")
    assert make_url(loaded.DATABASE_URL).query["channel_binding"] == value.strip()


def test_tls_settings_are_never_weakened_or_added():
    assert "sslmode" not in trim_url_whitespace(f"{POOLED} ")
    assert make_url(load(DATABASE_URL=f"{POOLED}?sslmode=verify-full ").DATABASE_URL).query["sslmode"] == "verify-full"


def test_local_urls_are_unchanged():
    for url in ("postgresql+psycopg://u:p@127.0.0.1:5436/dev", "sqlite://", "sqlite:///./test.db"):
        assert load(DATABASE_URL=url).DATABASE_URL == url


def test_runtime_and_migration_paths_both_get_the_trimmed_urls(monkeypatch):
    loaded = load(DATABASE_URL=f"{POOLED}?{QUERY} ", ALEMBIC_DATABASE_URL=f"{DIRECT}?{QUERY}\r\n")
    # Runtime: the engine is built from settings.DATABASE_URL.
    assert make_url(loaded.DATABASE_URL).query["channel_binding"] == "require"
    assert connect_args_for(loaded.DATABASE_URL) == {"prepare_threshold": None}  # pooled behaviour kept
    # Migrations: the release gate (and Alembic's env.py) read ALEMBIC_DATABASE_URL.
    monkeypatch.setattr(settings, "ALEMBIC_DATABASE_URL", loaded.ALEMBIC_DATABASE_URL)
    migration = make_url(release_migrate.migration_url())
    assert dict(migration.query) == {"sslmode": "require", "channel_binding": "require"}
    assert connect_args_for(loaded.ALEMBIC_DATABASE_URL) == {}  # direct host stays direct


def test_pooled_direct_separation_still_enforced(monkeypatch):
    loaded = load(DATABASE_URL=f"{POOLED}?{QUERY}", ALEMBIC_DATABASE_URL=f" {POOLED}?{QUERY} ")
    monkeypatch.setattr(settings, "ALEMBIC_DATABASE_URL", loaded.ALEMBIC_DATABASE_URL)
    with pytest.raises(release_migrate.ReleaseRefused, match="pooled"):
        release_migrate.migration_url()
