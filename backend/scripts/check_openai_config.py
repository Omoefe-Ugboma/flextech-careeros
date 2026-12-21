"""
Check the OpenAI configuration (Phase 4.1).

    python -m scripts.check_openai_config          # no network call
    python -m scripts.check_openai_config --live   # ONE small paid call

Without --live it never builds the OpenAI client and never touches the
network. It prints whether a key is set ("yes"/"no": never the key, its
length or any part of it), the resolved models and every limit.

With --live it makes exactly one structured call on a fixed synthetic
sentence (no retries, store=False, at most 2,000 output tokens, which
include any reasoning tokens) and prints
only the allowlisted usage fields. Errors print the failure reason and
status code only.
"""

import argparse
import sys
import time

from pydantic import BaseModel

from app.core.config import settings

LIVE_TEXT = "Synthetic check: the sky in this sentence is blue."
# Reasoning models (e.g. gpt-6-luna) count reasoning tokens against this
# cap, so 64 would cut the response off (approved change, 2026-12-16).
LIVE_MAX_OUTPUT_TOKENS = 2000

LIMITS = (
    "OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS",
    "OPENAI_GENERATION_MAX_OUTPUT_TOKENS",
    "OPENAI_MAX_CV_CHARS",
    "OPENAI_MAX_JOB_CHARS",
    "OPENAI_MAX_INPUT_TOKENS",
    "OPENAI_MAX_CONCURRENT_CALLS",
    "OPENAI_SLOT_WAIT_SECONDS",
    "OPENAI_MAX_RETRIES",
    "OPENAI_GENERATION_MAX_RETRIES",
    "OPENAI_DEADLINE_SECONDS",
    "CV_MAX_PDF_PAGES",
    "CV_PARSE_TIMEOUT_SECONDS",
    "CV_PARSE_MAX_PROCESSES",
)


class LiveCheck(BaseModel):
    colour: str


def describe() -> list[str]:
    lines = [
        f"key set: {'yes' if settings.OPENAI_API_KEY else 'no'}",
        f"extraction model: {settings.extraction_model}",
        f"generation model: {settings.generation_model}",
    ]
    lines += [f"{name}: {getattr(settings, name)}" for name in LIMITS]
    return lines


def live_check() -> list[str]:
    from app.integrations import openai_client

    started = time.perf_counter()

    try:
        client = openai_client.get_openai_client()
        result = openai_client.parse_structured(
            client,
            operation="config_check",
            model=settings.extraction_model,
            messages=[
                {"role": "system", "content": "Return the colour named in the text."},
                {"role": "user", "content": LIVE_TEXT},
            ],
            text_format=LiveCheck,
            max_output_tokens=LIVE_MAX_OUTPUT_TOKENS,
            empty_message="The live check returned no structured output.",
            max_retries=0,
        )
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        return [
            "live call: failed",
            f"reason: {openai_client.classify_ai_failure(exc)}",
            f"status code: {status if isinstance(status, int) else '-'}",
        ]

    return [
        "live call: ok",
        f"structured output valid: {isinstance(result, LiveCheck)}",
        f"seconds: {time.perf_counter() - started:.2f}",
        "usage: see the 'AI request' log line (tokens, response and request ids)",
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument(
        "--live",
        action="store_true",
        help="make ONE small paid OpenAI call (synthetic text)",
    )
    args = parser.parse_args(argv)

    for line in describe():
        print(line)

    if not args.live:
        print("live call: not made (run with --live to make one)")
        return 0

    if not settings.OPENAI_API_KEY:
        print("live call: not made (no key set)")
        return 1

    from app.core.logging_config import configure_logging

    configure_logging(settings.LOG_LEVEL, settings.LOG_FORMAT)

    lines = live_check()

    for line in lines:
        print(line)

    return 0 if lines[0] == "live call: ok" else 1


if __name__ == "__main__":
    sys.exit(main())
