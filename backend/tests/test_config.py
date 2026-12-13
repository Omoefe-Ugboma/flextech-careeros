import pytest

from app.core.config import ConfigurationError, Settings, load_settings


REQUIRED = {
    "DATABASE_URL": "postgresql+psycopg://user:db-secret-value@127.0.0.1:5436/db",
    "JWT_SECRET_KEY": "jwt-secret-value-for-tests",
}


@pytest.fixture
def isolated_env(monkeypatch):
    """
    Remove every setting from the process environment so each test
    controls exactly what Settings sees. Settings are built with
    _env_file=None so backend/.env is not read either.
    """

    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)

    return monkeypatch


def build(**values):
    return load_settings(_env_file=None, **values)


def test_settings_load_without_openai_key(isolated_env):
    settings = build(**REQUIRED)

    assert settings.OPENAI_API_KEY is None


def test_blank_openai_key_is_treated_as_unset(isolated_env):
    settings = build(**REQUIRED, OPENAI_API_KEY="   ")

    assert settings.OPENAI_API_KEY is None


def test_blank_resend_key_is_treated_as_unset(isolated_env):
    settings = build(**REQUIRED, RESEND_API_KEY="")

    assert settings.RESEND_API_KEY is None


def test_settings_read_values_from_environment(isolated_env):
    isolated_env.setenv("DATABASE_URL", REQUIRED["DATABASE_URL"])
    isolated_env.setenv("JWT_SECRET_KEY", REQUIRED["JWT_SECRET_KEY"])
    isolated_env.setenv("REFRESH_TOKEN_EXPIRE_DAYS", "3")

    settings = build()

    assert settings.DATABASE_URL.endswith("@127.0.0.1:5436/db")
    assert settings.REFRESH_TOKEN_EXPIRE_DAYS == 3


def test_default_cors_origins(isolated_env):
    settings = build(**REQUIRED)

    assert settings.CORS_ORIGINS == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


def test_cors_origins_accept_comma_separated_list(isolated_env):
    isolated_env.setenv(
        "CORS_ORIGINS",
        " https://app.example.com/ , http://localhost:5173 ",
    )

    settings = build(**REQUIRED)

    assert settings.CORS_ORIGINS == [
        "https://app.example.com",
        "http://localhost:5173",
    ]


def test_cors_origins_accept_json_list(isolated_env):
    isolated_env.setenv("CORS_ORIGINS", '["https://app.example.com"]')

    settings = build(**REQUIRED)

    assert settings.CORS_ORIGINS == ["https://app.example.com"]


def test_cors_wildcard_is_rejected(isolated_env):
    isolated_env.setenv("CORS_ORIGINS", "*")

    with pytest.raises(ConfigurationError, match="CORS_ORIGINS"):
        build(**REQUIRED)


def test_missing_required_settings_are_named(isolated_env):
    with pytest.raises(ConfigurationError) as exc_info:
        build()

    message = str(exc_info.value)

    assert "DATABASE_URL is required" in message
    assert "JWT_SECRET_KEY is required" in message


def test_configuration_error_does_not_reveal_secret_values(isolated_env):
    # DATABASE_URL (containing a password) is supplied, but the JWT
    # secret is missing, so validation fails with other inputs present.
    isolated_env.setenv("DATABASE_URL", REQUIRED["DATABASE_URL"])
    isolated_env.setenv("REFRESH_TOKEN_EXPIRE_DAYS", "not-a-number")

    with pytest.raises(ConfigurationError) as exc_info:
        build()

    message = str(exc_info.value)

    assert "JWT_SECRET_KEY is required" in message
    assert "REFRESH_TOKEN_EXPIRE_DAYS is invalid" in message
    assert "db-secret-value" not in message
    assert "not-a-number" not in message

    # The original pydantic error (which echoes inputs) is not chained.
    assert exc_info.value.__cause__ is None
    assert exc_info.value.__suppress_context__ is True


def test_settings_repr_hides_secrets(isolated_env):
    settings = build(
        **REQUIRED,
        OPENAI_API_KEY="sk-openai-secret-value",
        RESEND_API_KEY="resend-secret-value",
    )

    text = repr(settings) + str(settings)

    for secret in (
        "db-secret-value",
        "jwt-secret-value-for-tests",
        "sk-openai-secret-value",
        "resend-secret-value",
    ):
        assert secret not in text


def test_app_env_defaults_to_production(isolated_env):
    assert build(**REQUIRED).APP_ENV == "production"


def test_app_env_is_case_insensitive(isolated_env):
    assert build(**REQUIRED, APP_ENV=" Development ").APP_ENV == "development"


def test_unknown_app_env_is_rejected(isolated_env):
    with pytest.raises(ConfigurationError, match="APP_ENV"):
        build(**REQUIRED, APP_ENV="staging")
