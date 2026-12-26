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
import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"

# Extra headroom required between the longest AI call and crash recovery
# treating its claim as abandoned (see check_recovery_timeout).
RECOVERY_TIMEOUT_MARGIN_SECONDS = 30.0

# Phase 4.1: an OpenAI model name as accepted by the settings.
MODEL_NAME = re.compile(r"[A-Za-z0-9._:-]{1,100}")

# HS256 signs with this key: production refuses anything shorter.
JWT_SECRET_MIN_LENGTH = 32

DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]


class ConfigurationError(RuntimeError):
    """
    Raised when the application is missing configuration it needs.

    Messages name the setting involved but never include its value.
    """


class AIConfigurationError(ConfigurationError):
    """AI features are not configured (no OPENAI_API_KEY). Clients get a
    definite refusal, code ai_not_configured: nothing was started."""


# Whitespace, raw or percent-encoded, at either end of a query value.
_EDGE_WHITESPACE = re.compile(r"^(?:\s|%(?:20|09|0[aAdD]))+|(?:\s|%(?:20|09|0[aAdD]))+$")


def trim_url_whitespace(url: str) -> str:
    """Remove whitespace a copied connection string can pick up: around
    the whole URL, and around each query parameter's value (libpq refuses
    ``channel_binding=require `` rather than reading it as ``require``).

    Only surrounding whitespace goes. The scheme, credentials, host and
    path are untouched; every parameter is kept, in order, with its own
    encoding; and a value that is wrong for another reason stays wrong,
    so libpq still rejects it.
    """
    url = url.strip()
    base, separator, query = url.partition("?")
    if not separator:
        return url
    query, hash_sign, fragment = query.partition("#")
    parts = []
    for part in query.split("&"):
        name, equals, value = part.partition("=")
        parts.append(name.strip() + equals + _EDGE_WHITESPACE.sub("", value) if equals else part.strip())
    return base + "?" + "&".join(parts) + hash_sign + fragment


class Settings(BaseSettings):
    # Database. Required: there is no safe default connection string.
    # For the rebuild this points at careeros_rebuild_dev on port 5436.
    DATABASE_URL: str = Field(repr=False)

    # Optional URL for Alembic only, for the owner/migration role when
    # it differs from the application's restricted role
    # (docs/deployment-database-roles.md). Unset: Alembic uses
    # DATABASE_URL.
    ALEMBIC_DATABASE_URL: str | None = Field(default=None, repr=False)

    # AI. Optional so the application can start without a key; AI
    # features raise ConfigurationError when they are used without it.
    OPENAI_API_KEY: str | None = Field(default=None, repr=False)
    OPENAI_MODEL: str = "gpt-6-luna"
    # Phase 4.1: per-operation models. Unset: OPENAI_MODEL is used.
    OPENAI_EXTRACTION_MODEL: str | None = None
    OPENAI_GENERATION_MODEL: str | None = None

    # Phase 4.1 cost bounds (see app/integrations/openai_client.py).
    # Output cap per call; a response cut short is never saved.
    OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS: int = Field(default=6000, ge=256, le=16000)
    OPENAI_GENERATION_MAX_OUTPUT_TOKENS: int = Field(default=4000, ge=256, le=16000)
    # Input limits, checked before any call (text is never cut).
    OPENAI_MAX_CV_CHARS: int = Field(default=32000, ge=1000, le=500000)
    OPENAI_MAX_JOB_CHARS: int = Field(default=30000, ge=1000, le=500000)
    # Upper bound on input tokens: the UTF-8 byte length of the whole
    # request (a token always covers at least one byte).
    OPENAI_MAX_INPUT_TOKENS: int = Field(default=40000, ge=1000, le=1000000)
    # Provider requests in flight at once in this process. A slot is
    # released only when the request has really ended.
    OPENAI_MAX_CONCURRENT_CALLS: int = Field(default=4, ge=1, le=32)
    OPENAI_SLOT_WAIT_SECONDS: float = Field(default=10.0, gt=0, le=60)

    # Per-user limits on billable AI requests, over a rolling 24 hours
    # (app/services/ai_usage.py). 0 turns the operation off for users.
    AI_DAILY_LIMIT_CV_EXTRACTION: int = Field(default=20, ge=0, le=1000)
    AI_DAILY_LIMIT_JOB_DESCRIPTION_EXTRACTION: int = Field(default=50, ge=0, le=1000)
    AI_DAILY_LIMIT_APPLICATION_GENERATION: int = Field(default=30, ge=0, le=1000)
    AI_DAILY_LIMIT_INTERVIEW_PREPARATION: int = Field(default=10, ge=0, le=1000)
    # Retrieval (app/services/rag): embedding requests (each indexes one
    # CV or job, or embeds one question) and grounded document answers.
    AI_DAILY_LIMIT_DOCUMENT_EMBEDDING: int = Field(default=100, ge=0, le=5000)
    AI_DAILY_LIMIT_DOCUMENT_QUESTION: int = Field(default=30, ge=0, le=1000)

    # Retrieval-augmented generation. The embedding column is fixed at
    # 1536 dimensions (migration c4e7a1b9d2f5); OpenAI's text-embedding-3
    # models are asked for exactly that many.
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"
    RAG_TOP_K: int = Field(default=6, ge=1, le=20)
    # Cosine-similarity floors, calibrated on text-embedding-3-small
    # (docs/rag/evaluation.md). Questions against CV items: relevant
    # 0.35-0.45, unrelated 0.13-0.22. A requirement against CV items:
    # true matches 0.40-1.0 but unrelated technical terms reach ~0.41
    # ("Kubernetes" / "Backend engineer"), so evidence needs more.
    RAG_MIN_SIMILARITY: float = Field(default=0.30, ge=0.0, le=1.0)
    RAG_EVIDENCE_MIN_SIMILARITY: float = Field(default=0.45, ge=0.0, le=1.0)
    RAG_MAX_QUESTION_CHARS: int = Field(default=500, ge=20, le=2000)

    # Phase 4.1 document parsing limits (app/services/cv/text_extractor.py).
    CV_MAX_PDF_PAGES: int = Field(default=20, ge=1, le=200)
    CV_PARSE_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0, le=120)
    # One CV is read at a time; others wait their turn. Each parser may use
    # 128 MB, and with two, crafted CVs at the busiest moment left too
    # little of the 512 MB machine (risk D-6). 2 needs a larger machine.
    CV_PARSE_MAX_PROCESSES: int = Field(default=1, ge=1, le=2)

    # The most the whole application may spend on AI, in US dollars, per
    # UTC day and month (app/integrations/ai_budget.py). 0 stops all AI.
    # Keep the monthly one below the hard limit set at OpenAI.
    AI_DAILY_BUDGET_USD: Decimal = Field(default=Decimal("0.50"), ge=0, le=1000)
    AI_MONTHLY_BUDGET_USD: Decimal = Field(default=Decimal("4.00"), ge=0, le=10000)

    # OpenAI time limits. See app/integrations/openai_client.py.
    # Per network operation: waiting for a response / connecting.
    OPENAI_TIMEOUT_SECONDS: float = Field(default=60.0, gt=0)
    OPENAI_CONNECT_TIMEOUT_SECONDS: float = Field(default=5.0, gt=0)
    # Retries after a failed attempt (timeouts, connection errors,
    # 429 and 5xx only).
    OPENAI_MAX_RETRIES: int = Field(default=1, ge=0, le=5)
    # Retries for a candidate-requested application generation, which
    # may be billed per attempt. 0: one provider call per request.
    # Extraction keeps OPENAI_MAX_RETRIES.
    OPENAI_GENERATION_MAX_RETRIES: int = Field(default=0, ge=0, le=1)
    # Hard wall-clock limit for one complete AI operation, including
    # every attempt and the wait between them. The default equals the
    # worst case the limits above allow: 2 x (5 + 60) + 2 s backoff.
    OPENAI_DEADLINE_SECONDS: float = Field(default=132.0, gt=0)

    # Where the application is running. Defaults to production, so a
    # deployment that never sets it gets the safe behaviour. Only
    # development-only tools read it (scripts/dev_verification_link.py).
    APP_ENV: Literal["development", "test", "production"] = "production"

    # Test-only switches for the browser acceptance suite (e2e/). Both
    # are refused unless APP_ENV is "test" (see check_test_only_switches),
    # so a production or development deployment can never use them.
    # AI_PROVIDER=fake: deterministic local AI (app/integrations/fake_ai.py).
    # EMAIL_SINK_DIR: write emails as JSON files there instead of sending.
    AI_PROVIDER: Literal["openai", "fake"] = "openai"
    EMAIL_SINK_DIR: str | None = None

    # Crash recovery for abandoned processing claims.
    # See app/services/processing/recovery.py.
    PROCESSING_RECOVERY_ENABLED: bool = True
    # A claim older than this is considered abandoned and may be
    # reclaimed. Must exceed OPENAI_DEADLINE_SECONDS +
    # OPENAI_TIMEOUT_SECONDS + RECOVERY_TIMEOUT_MARGIN_SECONDS (a
    # minimum for normal cases, not a bound on abandoned AI requests).
    PROCESSING_RECOVERY_TIMEOUT_SECONDS: float = Field(default=600.0, gt=0)
    PROCESSING_RECOVERY_INTERVAL_SECONDS: float = Field(default=60.0, gt=0)
    PROCESSING_RECOVERY_BATCH_SIZE: int = Field(default=10, ge=1, le=100)
    # Attempts started per record content (1 = the initial run).
    PROCESSING_MAX_ATTEMPTS: int = Field(default=3, ge=1, le=10)
    # Feature E: the wait between a failed extraction attempt and a
    # user-requested retry (app.services.processing.retry).
    EXTRACTION_RETRY_COOLDOWN_SECONDS: int = Field(default=60, ge=0, le=3600)

    # Account deletion (docs/privacy/retention-and-deletion-policy.md).
    # A request waits this many days before the purge may erase it. The
    # purge itself is locked: ACCOUNT_PURGE_ENABLED is refused unless
    # APP_ENV=test, until the product owner approves the policy
    # (release_controls.RETENTION_POLICY_APPROVED). When enabled, the
    # application runs it by itself, at start and then this often.
    ACCOUNT_PURGE_INTERVAL_SECONDS: float = Field(default=3600.0, ge=60, le=86400)
    ACCOUNT_DELETION_GRACE_DAYS: int = Field(default=30, ge=1, le=365)
    ACCOUNT_PURGE_ENABLED: bool = False
    # Other retention periods, applied with the purge (services/retention.py).
    # Proposals until the owner approves the policy.
    FAILED_NOTICE_RETENTION_DAYS: int = Field(default=30, ge=1)
    INVITATION_RETENTION_DAYS: int = Field(default=30, ge=1)
    ARCHIVED_JOB_RETENTION_DAYS: int = Field(default=730, ge=30)

    # Data mode (app/core/release_controls.py). "demo" shows the
    # synthetic-data banner and requires a synthetic-data acknowledgement
    # on every CV upload. "live" (real candidate data) is refused outside
    # APP_ENV=test until the release is approved in code, and always needs
    # the owner's privacy notice address and version.
    DATA_MODE: Literal["demo", "live"] = "demo"
    # Lets visitors open the fixed view-only demo people without a password
    # (core/demo_accounts.py). Off unless the owner switches it on; has no
    # effect in "live" mode. The view-only rules apply either way.
    DEMO_LOGIN_ENABLED: bool = False
    PRIVACY_NOTICE_URL: str | None = None
    # When both are set, everyone registering must accept this version, and
    # existing users are asked again when it changes.
    PRIVACY_NOTICE_VERSION: str | None = Field(default=None, max_length=40)
    # Who may create an account: "open" (anyone) or "invited" (only an
    # address a platform administrator, or an organisation's administrator
    # for its own team, has invited).
    REGISTRATION_MODE: Literal["open", "invited"] = "open"
    REGISTRATION_INVITATION_EXPIRE_HOURS: int = Field(default=168, ge=1, le=720)
    REGISTRATION_INVITATIONS_PER_DAY: int = Field(default=20, ge=1, le=10000)
    # Second factor for platform administrators (services/auth/
    # second_factor.py). The key turns each stored salt into an
    # authenticator secret: changing it invalidates every setup. An
    # administrator who has set one up is always asked for it; "required"
    # also refuses administration to those who have not.
    SECOND_FACTOR_KEY: str | None = Field(default=None, repr=False)
    ADMIN_SECOND_FACTOR_REQUIRED: bool = False
    # Read uploaded CVs in the background, in order of arrival
    # (services/processing/cv_queue.py), instead of inside the upload.
    CV_QUEUE_ENABLED: bool = False
    # Candidates can send an approved application to the employer, and
    # organisations get a pipeline (services/employer_applications.py).
    EMPLOYER_APPLICATIONS_ENABLED: bool = False
    CV_QUEUE_WORKERS: int = Field(default=2, ge=1, le=4)
    PROCESSING_RECOVERY_SHUTDOWN_GRACE_SECONDS: float = Field(default=5.0, ge=0)

    # Authentication.
    JWT_SECRET_KEY: str = Field(repr=False)
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    # Refresh-token families (Phase 3.7).
    # W: an active token presented again more than this long after a
    # still-pending child was issued revokes the session. Must exceed
    # the browser's 90 s refresh retry deadline.
    REFRESH_REPEAT_WINDOW_SECONDS: int = Field(default=120, gt=0)
    # K: at most this many pending children per active token.
    REFRESH_MAX_PENDING: int = Field(default=3, ge=1, le=10)
    # Absolute session lifetime, counted from sign-in.
    REFRESH_FAMILY_MAX_DAYS: int = Field(default=30, gt=0)
    # How long a refresh waits for its session lock before 503
    # refresh_busy. Below the browser's 15 s attempt timeout.
    REFRESH_LOCK_TIMEOUT_SECONDS: float = Field(default=5.0, gt=0, lt=15)

    # Sign-in brute-force protection (Phase 2). An account is locked
    # after LOGIN_MAX_ACCOUNT_FAILURES wrong passwords within
    # LOGIN_WINDOW_MINUTES (a correct password resets the count); while
    # locked, every attempt gets the ordinary "invalid email or password"
    # answer, so the lock reveals nothing. When CLIENT_IP_HEADER is set,
    # one client address is also refused (429) after
    # LOGIN_MAX_CLIENT_FAILURES failures in the same window.
    LOGIN_MAX_ACCOUNT_FAILURES: int = Field(default=5, ge=3, le=50)
    LOGIN_MAX_CLIENT_FAILURES: int = Field(default=30, ge=5, le=1000)
    LOGIN_WINDOW_MINUTES: int = Field(default=15, ge=1, le=1440)
    LOGIN_ATTEMPT_RETENTION_HOURS: int = Field(default=24, ge=1, le=720)
    # Registration with an address that already has an account (or an
    # organisation email already registered) gets the same answer as a
    # new registration; the owner is emailed instead, at most once per
    # this many minutes, so the notice cannot flood their inbox (Phase 3).
    REGISTRATION_NOTICE_COOLDOWN_MINUTES: int = Field(default=60, ge=1, le=10080)
    # Public registration rate limit (Phase 3; services/auth/
    # registration_throttle.py). Every attempt counts, duplicates too.
    # Per client address only when CLIENT_IP_HEADER is set; the global
    # cap always applies. Proposed defaults: the owner confirms them.
    REGISTRATION_WINDOW_MINUTES: int = Field(default=60, ge=1, le=1440)
    REGISTRATION_MAX_PER_CLIENT: int = Field(default=10, ge=1, le=1000)
    REGISTRATION_MAX_GLOBAL: int = Field(default=300, ge=10, le=100000)
    REGISTRATION_MAX_PER_CLIENT_PER_DAY: int = Field(default=20, ge=1, le=10000)
    # Other public endpoints, per client address and hour (Phase 5;
    # services/auth/rate_limits.py). Only when CLIENT_IP_HEADER is set.
    EMAIL_REQUEST_MAX_PER_CLIENT: int = Field(default=20, ge=1, le=1000)
    LINK_USE_MAX_PER_CLIENT: int = Field(default=120, ge=10, le=10000)
    # Daily email shares, per UTC calendar day as Resend counts. The free
    # plan allows 100 a day in all: these two leave 25 for invitations,
    # notices and received mail. Raise them with the plan.
    VERIFICATION_EMAILS_PER_DAY: int = Field(default=50, ge=1, le=1000000)
    RESET_EMAILS_PER_DAY: int = Field(default=25, ge=1, le=1000000)
    # Reset emails, and separately repeated verification emails, that one
    # account can be sent in a day.
    ACCOUNT_EMAILS_PER_DAY: int = Field(default=5, ge=1, le=100)
    # Recruiter invitations (Phase 4): how long a link stays valid, and
    # how many invitations one organisation may send in 24 hours.
    INVITATION_EXPIRE_HOURS: int = Field(default=72, ge=1, le=336)
    INVITATIONS_PER_ORGANIZATION_PER_DAY: int = Field(default=50, ge=1, le=1000)
    # The header holding the visitor's address, set by the proxy in front
    # of the app (core/client_ip.py). Only Fly-Client-IP is accepted.
    # Unset (the default): no per-client limit. Behind Fly every request
    # comes from the proxy, so limiting by the peer address would let one
    # attacker lock everyone out. Before setting it, check on the live
    # platform that a visitor cannot choose its value
    # (docs/operations/visitor-address-and-rate-limits.md).
    CLIENT_IP_HEADER: str | None = Field(default=None, max_length=64)
    # Database pool (Phase 3; PostgreSQL only). Defaults equal
    # SQLAlchemy's, plus recycling. Per process: with N workers the server
    # sees up to N * (DB_POOL_SIZE + DB_MAX_OVERFLOW) connections.
    DB_POOL_SIZE: int = Field(default=5, ge=1, le=50)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0, le=100)
    DB_POOL_TIMEOUT_SECONDS: int = Field(default=30, ge=1, le=300)
    DB_POOL_RECYCLE_SECONDS: int = Field(default=1800, ge=60, le=86400)
    # The longest one SQL statement may run, waiting for a lock included,
    # in milliseconds (0: off). PostgreSQL then cancels it and the request
    # gets 503 server_busy. Migrations use their own connection and are
    # not affected.
    DB_STATEMENT_TIMEOUT_MS: int = Field(default=15000, ge=0, le=600000)
    # Password hashing (services/auth/password.py): each needs 64 MB, so
    # this many run at once per process; others wait, this many for at
    # most this long, before 503 server_busy.
    PASSWORD_HASH_MAX_CONCURRENT: int = Field(default=1, ge=1, le=16)
    PASSWORD_HASH_MAX_WAITING: int = Field(default=20, ge=0, le=35)
    PASSWORD_HASH_WAIT_SECONDS: float = Field(default=20.0, gt=0, le=60)
    COOKIE_SECURE: bool = False

    # Email. Delivery is disabled while RESEND_API_KEY is blank.
    RESEND_API_KEY: str | None = Field(default=None, repr=False)
    # Delivery reliability (Phase 3): transient failures (rate limit,
    # provider 5xx, network) are retried with exponential backoff under
    # one idempotency key, within EMAIL_SEND_DEADLINE_SECONDS in total. The
    # default leaves room for one retry after an attempt that timed out.
    EMAIL_SEND_ATTEMPTS: int = Field(default=3, ge=1, le=5)
    EMAIL_RETRY_BACKOFF_SECONDS: float = Field(default=0.5, ge=0, le=10)
    EMAIL_TIMEOUT_SECONDS: int = Field(default=10, ge=1, le=60)
    EMAIL_SEND_DEADLINE_SECONDS: int = Field(default=25, ge=1, le=120)
    # Organisation notices wait in email_outbox and are retried with
    # backoff until delivered or older than this (services/email_outbox.py).
    EMAIL_OUTBOX_MAX_AGE_HOURS: int = Field(default=72, ge=1, le=720)
    EMAIL_FROM: str = "FlexTech CareerOS <onboarding@resend.dev>"
    FRONTEND_URL: str = "http://localhost:5173"

    # Browser origins allowed to call the API with credentials.
    # Accepts a comma-separated list or a JSON list, for example:
    #   CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(default_factory=lambda: list(DEFAULT_CORS_ORIGINS))

    # Operational alerts (core/alerts.py). The webhook URL is a secret:
    # whoever holds it can post to the channel. Unset: alerts are logged only.
    ALERT_WEBHOOK_URL: str | None = Field(default=None, repr=False)
    ALERT_5XX_THRESHOLD: int = Field(default=5, ge=1, le=1000)
    ALERT_WINDOW_SECONDS: int = Field(default=300, ge=10, le=86400)
    ALERT_COOLDOWN_SECONDS: int = Field(default=900, ge=10, le=86400)
    # Unsent alerts and cooldowns survive a restart here (blank: memory
    # only). On Fly it is on the volume, next to the CV files.
    ALERT_STATE_DIR: str | None = "storage/ops"
    ALERT_MIN_FREE_MEMORY_MB: int = Field(default=64, ge=0, le=4096)
    ALERT_MIN_FREE_STORAGE_PERCENT: int = Field(default=10, ge=0, le=90)

    # Logging. "json" emits one JSON object per line (for log tools);
    # "text" is easier to read in a local terminal.
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    LOG_FORMAT: Literal["json", "text"] = "json"

    model_config = SettingsConfigDict(
        # CAREEROS_IGNORE_ENV_FILE=1 (browser acceptance suite) keeps a
        # developer's backend/.env, with its real keys, out of the run.
        env_file=None if os.environ.get("CAREEROS_IGNORE_ENV_FILE") == "1" else ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("DATABASE_URL", "ALEMBIC_DATABASE_URL", mode="before")
    @classmethod
    def use_the_installed_postgres_driver(cls, value):
        """Hosted providers (Neon, Fly) hand out ``postgresql://`` or
        ``postgres://`` URLs, which SQLAlchemy maps to psycopg2; this
        project installs psycopg 3. Other URLs are left unchanged."""
        if isinstance(value, str):
            value = trim_url_whitespace(value)
            for prefix in ("postgresql://", "postgres://"):
                if value.startswith(prefix):
                    return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    @field_validator("OPENAI_API_KEY", "RESEND_API_KEY", "ALERT_WEBHOOK_URL", "SECOND_FACTOR_KEY", mode="before")
    @classmethod
    def blank_secret_means_unset(cls, value):
        """Treat ``KEY=`` (blank) the same as the key being absent."""
        if isinstance(value, str) and not value.strip():
            return None

        return value

    @field_validator("ALERT_WEBHOOK_URL")
    @classmethod
    def alert_webhook_is_https(cls, value, info):
        # A test receiver on this computer may be plain HTTP (APP_ENV=test only).
        local = info.data.get("APP_ENV") == "test" and str(value).startswith("http://127.0.0.1:")
        if value is not None and not value.startswith("https://") and not local:
            raise ValueError("ALERT_WEBHOOK_URL must be an https:// URL.")
        return value

    @field_validator(
        "OPENAI_MODEL",
        "OPENAI_EXTRACTION_MODEL",
        "OPENAI_GENERATION_MODEL",
        mode="before",
    )
    @classmethod
    def validate_model_name(cls, value, info):
        """A model name: trimmed, 1-100 of A-Z a-z 0-9 . _ : -.

        The per-operation settings may be absent (None: fall back to
        OPENAI_MODEL); present but empty or invalid is refused, naming
        only the setting.
        """
        if value is None and info.field_name != "OPENAI_MODEL":
            return None

        if not isinstance(value, str) or not MODEL_NAME.fullmatch(value.strip()):
            raise ValueError(f"{info.field_name} must be 1-100 characters from A-Z a-z 0-9 . _ : -")

        return value.strip()

    @property
    def extraction_model(self) -> str:
        return self.OPENAI_EXTRACTION_MODEL or self.OPENAI_MODEL

    @property
    def generation_model(self) -> str:
        return self.OPENAI_GENERATION_MODEL or self.OPENAI_MODEL

    @field_validator("OPENAI_EMBEDDING_MODEL", mode="before")
    @classmethod
    def _embedding_model_supports_1536_dimensions(cls, value: Any) -> Any:
        """The stored vectors are 1536-dimensional; only models that can
        return exactly that many (the text-embedding-3 family, asked for
        1536 dimensions) may be configured."""
        if value is None:
            return "text-embedding-3-small"
        model = str(value).strip()
        if model not in {"text-embedding-3-small", "text-embedding-3-large"}:
            raise ValueError("OPENAI_EMBEDDING_MODEL must be text-embedding-3-small or text-embedding-3-large.")
        return model

    @field_validator("CLIENT_IP_HEADER", mode="before")
    @classmethod
    def only_a_trusted_address_header(cls, value):
        """The other address headers can be chosen by the visitor."""
        name = (value or "").strip()
        if not name:
            return None
        if name.lower() != "fly-client-ip":
            raise ValueError("CLIENT_IP_HEADER must be Fly-Client-IP or unset.")
        return "Fly-Client-IP"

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

        origins = [str(origin).strip().rstrip("/") for origin in value if str(origin).strip()]

        # The API sends credentials (the refresh-token cookie), and
        # browsers reject a wildcard origin for credentialed requests.
        # Every allowed origin must therefore be listed explicitly.
        if "*" in origins:
            raise ValueError("CORS_ORIGINS cannot contain '*'; list each origin explicitly.")

        return origins

    @model_validator(mode="after")
    def check_test_only_switches(self):
        if self.APP_ENV != "test" and (self.AI_PROVIDER != "openai" or self.EMAIL_SINK_DIR):
            raise ValueError("AI_PROVIDER=fake and EMAIL_SINK_DIR are allowed only when APP_ENV=test.")
        return self

    @model_validator(mode="after")
    def check_production_secrets(self):
        """A deployment that declares APP_ENV=production (fly.toml does)
        refuses to start with a guessable signing key or insecure
        cookies. APP_ENV also defaults to production when unset; that
        default is not checked here, so local runs and tests that leave
        it unset keep their short throwaway keys."""
        if self.APP_ENV == "production" and "APP_ENV" in self.model_fields_set:
            if len(self.JWT_SECRET_KEY) < JWT_SECRET_MIN_LENGTH:
                raise ValueError(
                    f"JWT_SECRET_KEY must be at least {JWT_SECRET_MIN_LENGTH} characters in production "
                    '(generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))").'
                )
            if not self.COOKIE_SECURE:
                raise ValueError("COOKIE_SECURE must be true in production.")
        return self

    @model_validator(mode="after")
    def check_data_mode(self):
        from app.core.release_controls import live_mode_problem, live_safeguard_problem

        problem = live_mode_problem(
            data_mode=self.DATA_MODE,
            app_env=self.APP_ENV,
            notice_url=self.PRIVACY_NOTICE_URL,
            notice_version=self.PRIVACY_NOTICE_VERSION,
        ) or live_safeguard_problem(
            data_mode=self.DATA_MODE,
            app_env=self.APP_ENV,
            second_factor=self.ADMIN_SECOND_FACTOR_REQUIRED,
            purge=self.ACCOUNT_PURGE_ENABLED,
        )
        if problem:
            raise ValueError(problem)
        return self

    @model_validator(mode="after")
    def check_second_factor_key(self):
        if self.SECOND_FACTOR_KEY is not None and len(self.SECOND_FACTOR_KEY) < JWT_SECRET_MIN_LENGTH:
            raise ValueError(f"SECOND_FACTOR_KEY must be at least {JWT_SECRET_MIN_LENGTH} characters.")
        if self.ADMIN_SECOND_FACTOR_REQUIRED and self.SECOND_FACTOR_KEY is None:
            raise ValueError("ADMIN_SECOND_FACTOR_REQUIRED needs SECOND_FACTOR_KEY.")
        return self

    @model_validator(mode="after")
    def check_purge_locked(self):
        from app.core.release_controls import RETENTION_POLICY_APPROVED

        if self.ACCOUNT_PURGE_ENABLED and self.APP_ENV != "test" and not RETENTION_POLICY_APPROVED:
            raise ValueError(
                "ACCOUNT_PURGE_ENABLED is allowed only when APP_ENV=test until the retention policy is approved."
            )
        return self

    @model_validator(mode="after")
    def check_refresh_family_lifetime(self):
        if self.REFRESH_FAMILY_MAX_DAYS < self.REFRESH_TOKEN_EXPIRE_DAYS:
            raise ValueError("REFRESH_FAMILY_MAX_DAYS must be at least REFRESH_TOKEN_EXPIRE_DAYS")

        return self

    @model_validator(mode="after")
    def check_recovery_timeout(self):
        # A healthy AI call may run for up to OPENAI_DEADLINE_SECONDS,
        # and a helper thread abandoned at the deadline typically ends
        # within one more OPENAI_TIMEOUT_SECONDS. A shorter recovery
        # timeout would treat live work as abandoned. This is NOT a
        # guarantee: the read timeout applies to each socket read, so
        # a response that keeps arriving a little at a time can keep
        # an abandoned request running longer (see
        # app.integrations.openai_client._run_with_hard_limit).
        minimum = self.OPENAI_DEADLINE_SECONDS + self.OPENAI_TIMEOUT_SECONDS + RECOVERY_TIMEOUT_MARGIN_SECONDS

        if self.PROCESSING_RECOVERY_TIMEOUT_SECONDS <= minimum:
            raise ValueError(
                "PROCESSING_RECOVERY_TIMEOUT_SECONDS must be greater than "
                "OPENAI_DEADLINE_SECONDS + OPENAI_TIMEOUT_SECONDS + "
                f"{RECOVERY_TIMEOUT_MARGIN_SECONDS:g}"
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
            "Invalid application configuration: " + "; ".join(problems) + f". Check the environment or {ENV_FILE.name}."
        ) from None


settings = load_settings()
