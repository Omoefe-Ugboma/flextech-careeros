"""A deterministic local embedder for retrieval tests.

Hashed bag of words into 1536 dimensions, L2-normalised: texts that
share words are close, unrelated texts are near-orthogonal. It exercises
the same storage, filtering and ranking code as the real embeddings;
the opt-in live tests (test_rag_live.py) use OpenAI itself.
"""

import hashlib
import math
import re

from app.models.vector_type import EMBEDDING_DIMENSIONS

STOPWORDS = frozenset(
    "a an and are as at be by did do does for from have has i in is it my of on or the to was were what which "
    "with you your me am this that".split()
)


def fake_embed_one(text: str) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for word in re.findall(r"[a-z0-9+#]+", text.lower()):
        if word in STOPWORDS:
            continue
        digest = hashlib.sha256(word.encode()).digest()
        vector[int.from_bytes(digest[:4], "big") % EMBEDDING_DIMENSIONS] += 1.0
    norm = math.sqrt(sum(x * x for x in vector))
    if not norm:
        vector[0] = 1.0
        return vector
    return [x / norm for x in vector]


class FakeEmbedder:
    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [fake_embed_one(t) for t in texts]

    @property
    def texts(self) -> list[str]:
        return [t for call in self.calls for t in call]
