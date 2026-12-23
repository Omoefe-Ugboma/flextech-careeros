"""OpenAI embeddings, under the same controls as every other AI call.

* One request per call, inside ``call_with_deadline`` (per-operation
  timeouts, an overall deadline, retries only for timeouts, connection
  errors, 408, 429 and 5xx; quota exhaustion is never retried).
* The caller holds a concurrency slot (``reserved_call_slot``) and has
  already counted the request against the user's daily limit.
* Each attempt is logged with allowlisted fields only (never the text).
* 1536 dimensions are requested explicitly, matching the stored column.

Tests replace ``embed_texts`` (app.services.rag.embedder) with a
deterministic local embedder; the live provider tests are opt-in.
"""

from typing import Any

from app.core.config import settings
from app.integrations.openai_client import call_with_deadline, get_openai_client
from app.models.vector_type import EMBEDDING_DIMENSIONS

# The embeddings endpoint accepts up to 2048 inputs per request; CareerOS
# never needs more than a CV's items or a job's chunks.
MAX_INPUTS = 256
# Inputs are short CV items or ~1000-character job chunks; this bound
# keeps one request well under the 8192-token per-input limit.
MAX_INPUT_CHARS = 6000


class EmbeddingInputError(ValueError):
    pass


def embed_texts(texts: list[str], *, operation: str = "document_embedding") -> list[list[float]]:
    if not texts:
        return []
    if len(texts) > MAX_INPUTS:
        raise EmbeddingInputError(f"At most {MAX_INPUTS} texts can be embedded at once.")
    inputs = [t[:MAX_INPUT_CHARS] for t in texts]
    if any(not t.strip() for t in inputs):
        raise EmbeddingInputError("Empty text cannot be embedded.")

    client = get_openai_client()
    model = settings.OPENAI_EMBEDDING_MODEL

    def attempt(timeout: Any):
        return client.embeddings.create(
            model=model,
            input=inputs,
            dimensions=EMBEDDING_DIMENSIONS,
            encoding_format="float",
            timeout=timeout,
        )

    response = call_with_deadline(
        attempt,
        operation=operation,
        model=model,
        # A token covers at least one byte.
        max_input_tokens=sum(len(text.encode("utf-8")) for text in inputs),
        max_output_tokens=0,
    )
    vectors = [item.embedding for item in sorted(response.data, key=lambda d: d.index)]
    if len(vectors) != len(inputs) or any(len(v) != EMBEDDING_DIMENSIONS for v in vectors):
        raise ValueError("The embedding response did not match the request.")
    return vectors
