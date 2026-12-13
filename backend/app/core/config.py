"""
Centralised application configuration.

All environment-driven settings live here. Other modules import the
shared ``settings`` object instead of reading environment variables
themselves, so there is one place to see (and validate) what the
application needs in order to run.

Values are read from real environment variables first, then from
``backend/.env``. The ``.env`` path is resolved relative to this file,
so the backend loads the same configuration whether it is started
from the ``backend`` directory or from the repository root.
"""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"

DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]


class ConfigurationError(RuntimeError):
    """
    Raised when the application is missing configuration it needs.

    Messages name the setting involved but never include its value.
    """


class Settings(BaseSettings):
    # Database. Required: there is no safe default connection string.
    # For the rebuild this points at careeros_rebuild_dev on port 5436.
    DATABASE_URL: str = Field(repr=False)

    # AI. Optional so the application can start without a key; AI
    # features raise ConfigurationError when they are used without it.
    OPENAI_API_KEY: str | None = Field(default=None, repr=False)
    OPENAI_MODEL: str = "gpt-4.1-mini"

    # OpenAI time limits. See app/integrations/openai_client.py.
    # Per network operation: waiting for a response / connecting.
    OPENAI_TIMEOUT_SECONDS: float = Field(default=60.0, gt=0)
    OPENAI_CONNECT_TIMEOUT_SECONDS: float = Field(default=5.0, gt=0)
    # Retries after a failed attempt (timeouts, connection errors,
    # 429 and 5xx only).
    OPENAI_MAX_RETRIES: int = Field(default=1, ge=0, le=5)
    # Hard wall-clock limit for one complete AI operation, including
    # every attempt and the wait between them. The default equals the
    # worst case the limits above allow: 2 x (5 + 60) + 2 s backoff.
    OPENAI_DEADLINE_SECONDS: float = Field(default=132.0, gt=0)

    # Where the application is running. Defaults to production, so a
    # deployment that never sets it gets the safe behaviour. Only
    # development-only tools read it (scripts/dev_verification_link.py).
    APP_ENV: Literal["development", "test", "production"] = "production"

    # Crash recovery for abandoned processing claims.
    # See app/services/processing/recovery.py.
    PROCESSING_RECOVERY_ENABLED: bool = True
    # A claim older than this is considered abandoned and may be
    # reclaimed. Must exceed OPENAI_DEADLINE_SECONDS.
    PROCESSING_RECOVERY_TIMEOUT_SECONDS: float = Field(default=600.0, gt=0)
    PROCESSING_RECOVERY_INTERVAL_SECONDS: float = Field(default=60.0, gt=0)
    PROCESSING_RECOVERY_BATCH_SIZE: int = Field(default=10, ge=1, le=100)
    # Attempts started per record content (1 = the initial run).
    PROCESSING_MAX_ATTEMPTS: int = Field(default=3, ge=1, le=10)
    PROCESSING_RECOVERY_SHUTDOWN_GRACE_SECONDS: float = Field(default=5.0, ge=0)

    # Authentication.
    JWT_SECRET_KEY: str = Field(repr=False)
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    COOKIE_SECURE: bool = False

    # Email. Delivery is disabled while RESEND_API_KEY is blank.
    RESEND_API_KEY: str | None = Field(default=None, repr=False)
    EMAIL_FROM: str = "FlexTech CareerOS <onboarding@resend.dev>"
    FRONTEND_URL: str = "http://localhost:5173"

    # Browser origins allowed to call the API with credentials.
    # Accepts a comma-separated list or a JSON list, for example:
    #   CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: list(DEFAULT_CORS_ORIGINS)
    )

    # Logging. "json" emits one JSON object per line (for log tools);
    # "text" is easier to read in a local terminal.
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    LOG_FORMAT: Literal["json", "text"] = "json"

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("OPENAI_API_KEY", "RESEND_API_KEY", mode="before")
    @classmethod
    def blank_secret_means_unset(cls, value):
        """Treat ``KEY=`` (blank) the same as the key being absent."""
        if isinstance(value, str) and not value.strip():
            return None

        return value

    @field_validator("APP_ENV", mode="before")
    @classmethod
    def normalise_app_env(cls, value):
        """Accept ``Development`` etc. regardless of case."""
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("LOG_LEVEL", "LOG_FORMAT", mode="before")
    @classmethod
    def normalise_logging_options(cls, value):
        """Accept ``info`` / ``JSON`` etc. regardless of case."""
        if not isinstance(value, str):
            return value

        value = value.strip()

        return value.lower() if value.lower() in {"json", "text"} else value.upper()

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value):
        if isinstance(value, str):
            stripped = value.strip()

            if stripped.startswith("["):
                value = json.loads(stripped)
            else:
                value = stripped.split(",")

        origins = [
            str(origin).strip().rstrip("/")
            for origin in value
            if str(origin).strip()
        ]

        # The API sends credentials (the refresh-token cookie), and
        # browsers reject a wildcard origin for credentialed requests.
        # Every allowed origin must therefore be listed explicitly.
        if "*" in origins:
            raise ValueError(
                "CORS_ORIGINS cannot contain '*'; list each origin explicitly."
            )

        return origins

    @model_validator(mode="after")
    def check_recovery_timeout(self):
        # A healthy AI call may run for up to OPENAI_DEADLINE_SECONDS;
        # a shorter recovery timeout would reclaim it routinely.
        if self.PROCESSING_RECOVERY_TIMEOUT_SECONDS <= self.OPENAI_DEADLINE_SECONDS:
            raise ValueError(
                "PROCESSING_RECOVERY_TIMEOUT_SECONDS must be greater than "
                "OPENAI_DEADLINE_SECONDS"
            )

        return self


def load_settings(**overrides) -> Settings:
    """
    Build the settings object.

    Pydantic's own validation errors echo the input values, which may
    include secrets such as the database password. This wrapper reports
    only which settings are missing or invalid.
    """

    try:
        return Settings(**overrides)

    except ValidationError as exc:
        problems = []

        for error in exc.errors():
            field = ".".join(str(part) for part in error["loc"]) or "settings"

            if error["type"] == "missing":
                problems.append(f"{field} is required but not set")
            else:
                # Pydantic's "msg" describes the rule that failed; unlike
                # the full error it does not include the input value.
                problems.append(f"{field} is invalid ({error['msg']})")

        raise ConfigurationError(
            "Invalid application configuration: "
            + "; ".join(problems)
            + f". Check the environment or {ENV_FILE.name}."
        ) from None


settings = load_settings()
