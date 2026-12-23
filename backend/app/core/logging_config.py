"""
Central logging configuration.

Every log line carries the same core fields: timestamp (UTC), level,
logger name, request ID and message, plus any context passed with
``extra={...}``. In JSON mode each line is a single JSON object, which
log platforms can index and search by field (for example "all lines for
request_id X" or "all failure_reason=provider_timeout").

Redaction is a safety net, not the primary control. Application code
must still avoid logging personal data; the redactor catches mistakes
such as a token or connection string ending up in an exception message.
"""

import json
import logging
import re
import sys
from datetime import datetime, timezone

from app.core.request_context import get_request_id


REDACTED = "[REDACTED]"

# Attributes every LogRecord has. Anything else on a record was passed
# through ``extra={...}`` and is emitted as structured context.
_STANDARD_RECORD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {
    "message",
    "asctime",
    "request_id",
    "taskName",
}

# Context keys whose values are never written, whatever they contain.
_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "api_key",
    "apikey",
    "cookie",
    "cv_text",
    "extracted_text",
)

# Patterns removed from the final log text, in this order.
_REDACTION_PATTERNS: list[tuple[re.Pattern, str]] = [
    # Credentials inside URLs: scheme://user:password@host
    (
        re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://[^\s:/@]+:)[^\s@/]+@"),
        r"\1" + REDACTED + "@",
    ),
    # Authorization: Bearer <token>
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer " + REDACTED),
    # JSON Web Tokens (three base64url segments, header starts "eyJ").
    (re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]*"), REDACTED),
    # OpenAI-style and Resend-style API keys.
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"), REDACTED),
    (re.compile(r"\bre_[A-Za-z0-9_]{8,}"), REDACTED),
    # key=value or "key": "value" pairs with a sensitive key name.
    (
        re.compile(
            r'(?i)("?\b(?:password|new_password|passwd|secret|token|'
            r'access_token|refresh_token|api_key)"?\s*[:=]\s*"?)[^"\s,&}]+'
        ),
        r"\1" + REDACTED,
    ),
    # Email addresses (personal data).
    (
        re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        "[REDACTED_EMAIL]",
    ),
]


def redact(text: str) -> str:
    for pattern, replacement in _REDACTION_PATTERNS:
        text = pattern.sub(replacement, text)

    return text


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def _context_fields(record: logging.LogRecord) -> dict:
    fields = {}

    for key, value in vars(record).items():
        if key in _STANDARD_RECORD_ATTRS or key.startswith("_"):
            continue

        fields[key] = REDACTED if _is_sensitive_key(key) else value

    return fields


class RequestIdFilter(logging.Filter):
    """Attach the current request ID to every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", None):
            record.request_id = get_request_id() or "-"

        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": record.getMessage(),
        }

        payload.update(_context_fields(record))

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return redact(json.dumps(payload, default=str, ensure_ascii=False))


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        timestamp = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds")

        line = (
            f"{timestamp} {record.levelname:<8} {record.name} "
            f"[{getattr(record, 'request_id', '-')}] {record.getMessage()}"
        )

        context = _context_fields(record)

        if context:
            line += " " + " ".join(f"{k}={v}" for k, v in context.items())

        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)

        return redact(line)


def configure_logging(level: str = "INFO", log_format: str = "json") -> None:
    """
    Install the application's log handler on the root logger.

    Safe to call more than once: a previously installed CareerOS
    handler is replaced rather than duplicated.
    """

    root = logging.getLogger()

    for handler in list(root.handlers):
        if getattr(handler, "_careeros_handler", False):
            root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stderr)
    handler._careeros_handler = True
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(JsonFormatter() if log_format == "json" else TextFormatter())

    root.addHandler(handler)
    root.setLevel(level)
    # These log every URL they call, and the alert webhook's is a secret.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
