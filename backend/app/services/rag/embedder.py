"""The single seam between retrieval and the embedding provider.

Production uses OpenAI (app.integrations.embeddings). Tests replace
``embed`` with a deterministic local embedder; the opt-in live tests
call the real provider.
"""

from app.integrations import embeddings


def embed(texts: list[str]) -> list[list[float]]:
    return embeddings.embed_texts(texts)
