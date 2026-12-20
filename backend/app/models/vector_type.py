"""A pgvector column without a new dependency.

On PostgreSQL the column is ``extensions.vector(n)`` (the extension
lives in its own schema, migration c4e7a1b9d2f5); values travel as the
extension's text form ``[x,y,...]``. On SQLite, used by the unit tests,
the same column is JSON and similarity is computed in Python
(app/services/rag/retrieval.py).
"""

from typing import Any

from sqlalchemy import JSON
from sqlalchemy.types import UserDefinedType

EMBEDDING_DIMENSIONS = 1536


class Vector(UserDefinedType):
    cache_ok = True

    def __init__(self, dimensions: int = EMBEDDING_DIMENSIONS):
        self.dimensions = dimensions

    def get_col_spec(self, **kw: Any) -> str:
        return f"extensions.vector({self.dimensions})"

    def bind_processor(self, dialect):
        def process(value):
            if value is None:
                return None
            return "[" + ",".join(repr(float(x)) for x in value) + "]"

        return process

    def result_processor(self, dialect, coltype):
        def process(value):
            if value is None or isinstance(value, list):
                return value
            return [float(x) for x in str(value).strip("[]").split(",") if x]

        return process


def embedding_column_type():
    return Vector().with_variant(JSON(), "sqlite")
