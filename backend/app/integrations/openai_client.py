"""
Lazily created OpenAI client.

The client is built the first time an AI feature needs it, not when
the application imports its modules. This lets the API start (and
serve every non-AI endpoint) without an OpenAI API key, and turns a
missing key into a clear ConfigurationError at the point of use.
"""

from functools import lru_cache

from openai import OpenAI

from app.core.config import ConfigurationError, settings


MISSING_KEY_MESSAGE = (
    "AI features are not configured: OPENAI_API_KEY is not set."
)


@lru_cache(maxsize=1)
def get_openai_client() -> OpenAI:
    """
    Return the shared OpenAI client, creating it on first use.

    The client is cached so its HTTP connection pool is reused.
    A failed attempt (missing key) is not cached, so setting the key
    later and calling again works.
    """

    api_key = settings.OPENAI_API_KEY

    if not api_key:
        raise ConfigurationError(MISSING_KEY_MESSAGE)

    return OpenAI(api_key=api_key)
