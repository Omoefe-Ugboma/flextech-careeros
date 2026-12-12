from app.core.config import settings
from app.integrations.openai_client import (
    InvalidAIResponseError,
    call_with_deadline,
    get_openai_client,
)
from app.schemas.job_description import JobDescriptionExtraction


def extract_job_requirements(
    description: str,
) -> JobDescriptionExtraction:

    if not description.strip():
        raise ValueError("Job description cannot be empty.")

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
                        "You are an expert technical recruitment analyst. "
                        "Extract requirements strictly from the supplied "
                        "job description. Never invent qualifications, "
                        "skills, responsibilities, or experience requirements. "
                        "Separate required skills from preferred skills. "
                        "Preserve experience requirements in their original wording, "
                        "including ranges such as 3-5 years or phrases such as "
                        "'at least 3 years'. "
                        "If experience requirements are not explicitly stated, "
                        "return null for experience_requirement. "
                        "If information is missing, use null for optional fields "
                        "and empty lists for collections."
                    ),
                },
                {
                    "role": "user",
                    "content": description,
                },
            ],
            text_format=JobDescriptionExtraction,
            timeout=timeout,
        )

    response = call_with_deadline(parse, operation="job_description_extraction")

    result = response.output_parsed

    if result is None:
        raise InvalidAIResponseError(
            "AI could not extract job requirements."
        )

    return result
