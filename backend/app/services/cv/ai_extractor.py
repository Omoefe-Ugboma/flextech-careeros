from app.core.config import settings
from app.integrations.openai_client import (
    InvalidAIResponseError,
    call_with_deadline,
    get_openai_client,
)
from app.schemas.cv_extraction import CVExtraction


def extract_candidate_information(cv_text: str) -> CVExtraction:
    if not cv_text.strip():
        raise ValueError("CV text cannot be empty.")

    # Raises ConfigurationError if OPENAI_API_KEY is not set.
    client = get_openai_client()

    # One attempt; call_with_deadline handles retries and the overall
    # deadline, and passes the timeout for this attempt.
    def parse(timeout):
        return client.responses.parse(
            model=settings.OPENAI_MODEL,
            input=[
                {
                    "role": "system",
                    "content": (
                        "You are a professional CV information extraction "
                        "assistant. Extract information strictly from the "
                        "provided CV. Never invent or assume information. "
                        "Use null for missing individual fields and empty "
                        "lists for missing collections. Preserve the "
                        "candidate's original meaning. "
                        "For education, keep the complete qualification "
                        "title in qualification. When that title or the CV "
                        "explicitly states a subject (for example 'BSc "
                        "(Hons) Computer Science'), also put that subject, "
                        "in the CV's wording, in field_of_study. If no "
                        "subject is stated, use null for field_of_study; "
                        "never guess it from skills, employment history or "
                        "the institution."
                    ),
                },
                {
                    "role": "user",
                    "content": cv_text,
                },
            ],
            text_format=CVExtraction,
            timeout=timeout,
        )

    response = call_with_deadline(parse, operation="cv_extraction")

    result = response.output_parsed

    if result is None:
        raise InvalidAIResponseError(
            "AI could not extract structured CV information."
        )

    return result
