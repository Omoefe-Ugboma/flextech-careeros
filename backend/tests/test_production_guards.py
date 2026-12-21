"""Production-only configuration guards: a guessable JWT signing key or
insecure cookies stop the application from starting with APP_ENV=production.
Other environments keep their short throwaway keys. The values here are
synthetic."""

import pytest

from app.core.config import ConfigurationError, JWT_SECRET_MIN_LENGTH, load_settings

from test_config import isolated_env  # noqa: F401  (fixture)

URL = "postgresql+psycopg://user:db-secret-value@127.0.0.1:5436/db"
STRONG = "s" * JWT_SECRET_MIN_LENGTH


def build(**values):
    return load_settings(_env_file=None, DATABASE_URL=URL, **values)


def test_production_refuses_a_short_signing_key(isolated_env):
    with pytest.raises(ConfigurationError) as caught:
        build(APP_ENV="production", JWT_SECRET_KEY="s" * (JWT_SECRET_MIN_LENGTH - 1), COOKIE_SECURE=True)
    assert "JWT_SECRET_KEY must be at least 32 characters" in str(caught.value)
    # The key itself is never echoed.
    assert "s" * (JWT_SECRET_MIN_LENGTH - 1) not in str(caught.value)


def test_production_refuses_insecure_cookies(isolated_env):
    with pytest.raises(ConfigurationError) as caught:
        build(APP_ENV="production", JWT_SECRET_KEY=STRONG, COOKIE_SECURE=False)
    assert "COOKIE_SECURE must be true in production" in str(caught.value)


def test_production_accepts_a_strong_key_and_secure_cookies(isolated_env):
    settings = build(APP_ENV="Production", JWT_SECRET_KEY=STRONG, COOKIE_SECURE=True)
    assert settings.APP_ENV == "production"


@pytest.mark.parametrize("env", ["development", "test"])
def test_other_environments_keep_short_keys(isolated_env, env):
    assert build(APP_ENV=env, JWT_SECRET_KEY="short").JWT_SECRET_KEY == "short"


def test_the_unset_default_is_not_checked(isolated_env):
    # APP_ENV defaults to production; only a declared production is checked.
    assert build(JWT_SECRET_KEY="short").APP_ENV == "production"


def test_production_declared_in_the_environment_is_checked(isolated_env):
    isolated_env.setenv("APP_ENV", "production")
    with pytest.raises(ConfigurationError, match="JWT_SECRET_KEY must be at least"):
        build(JWT_SECRET_KEY="short", COOKIE_SECURE=True)


def test_fly_configuration_declares_production_with_secure_cookies():
    from pathlib import Path

    fly = (Path(__file__).resolve().parents[2] / "fly.toml").read_text(encoding="utf-8")
    assert 'APP_ENV = "production"' in fly and 'COOKIE_SECURE = "true"' in fly
