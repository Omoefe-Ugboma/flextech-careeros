from app.core.config import settings
from app.integrations.openai_client import (
    InvalidAIResponseError,
    get_openai_client,
)
from app.schemas.cv_extraction import CVExtraction


def extract_candidate_information(cv_text: str) -> CVExtraction:
    if not cv_text.strip():
        raise ValueError("CV text cannot be empty.")

    # Raises ConfigurationError if OPENAI_API_KEY is not set.
    client = get_openai_client()

    response = client.responses.parse(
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
                    "candidate's original meaning."
                ),
            },
            {
                "role": "user",
                "content": cv_text,
            },
        ],
        text_format=CVExtraction,
    )

    result = response.output_parsed

    if result is None:
        raise InvalidAIResponseError(
            "AI could not extract structured CV information."
        )

    return result
