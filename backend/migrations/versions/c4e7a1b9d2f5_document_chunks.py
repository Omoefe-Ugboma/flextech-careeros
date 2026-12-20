"""retrieval chunks (pgvector) and two AI usage operations

Additive only:

* Creates schema ``extensions`` (if missing) and the ``vector``
  extension in it (if missing). The extension lives outside ``public``
  so that nothing in ``public`` owns it; USAGE on the schema is granted
  to PUBLIC so the application's database role can use the type and
  its operators (the schema holds only extension objects).
* document_chunks: embedded retrieval chunks with their ownership
  metadata (candidate and CV, or job and organisation), cascading with
  their source, and an HNSW cosine index on the embedding.
* ai_usage_events: the operation check constraint is replaced by one
  that also allows 'document_embedding' and 'document_question'. Every
  existing row satisfies both versions.

Downgrade drops document_chunks and restores the narrower constraint
(refused by PostgreSQL if rows use the new operations). It leaves the
extension and schema in place: other objects may use them.

Revision ID: c4e7a1b9d2f5
Revises: 8b4e2f6a9c17
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.types import UserDefinedType


revision: str = "c4e7a1b9d2f5"
down_revision: Union[str, Sequence[str], None] = "8b4e2f6a9c17"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_OPERATIONS = ("cv_extraction", "job_description_extraction", "application_generation", "interview_preparation")
NEW_OPERATIONS = OLD_OPERATIONS + ("document_embedding", "document_question")


class _Vector1536(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kw):
        return "extensions.vector(1536)"


def _operations_check(operations) -> str:
    return "operation IN (" + ", ".join(f"'{o}'" for o in operations) + ")"


def upgrade() -> None:
    connection = op.get_bind()
    postgres = connection.dialect.name == "postgresql"

    if postgres:
        op.execute("CREATE SCHEMA IF NOT EXISTS extensions")
        op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions")
        op.execute("GRANT USAGE ON SCHEMA extensions TO PUBLIC")

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_type", sa.String(length=10), nullable=False),
        sa.Column("candidate_id", sa.Integer(), sa.ForeignKey("candidates.id", ondelete="CASCADE")),
        sa.Column("cv_document_id", sa.Integer(), sa.ForeignKey("cv_documents.id", ondelete="CASCADE")),
        sa.Column("job_description_id", sa.Integer(), sa.ForeignKey("job_descriptions.id", ondelete="CASCADE")),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE")),
        sa.Column("item_ref", sa.String(length=120), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding_model", sa.String(length=64), nullable=False),
        sa.Column("embedding", _Vector1536() if postgres else sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("source_type IN ('cv', 'job')", name="ck_document_chunks_source_type"),
        sa.CheckConstraint(
            "(source_type = 'cv' AND candidate_id IS NOT NULL AND cv_document_id IS NOT NULL "
            "AND job_description_id IS NULL) OR "
            "(source_type = 'job' AND job_description_id IS NOT NULL AND candidate_id IS NULL "
            "AND cv_document_id IS NULL)",
            name="ck_document_chunks_owner",
        ),
    )
    op.create_index("ix_document_chunks_cv", "document_chunks", ["cv_document_id"])
    op.create_index("ix_document_chunks_candidate", "document_chunks", ["candidate_id"])
    op.create_index("ix_document_chunks_job", "document_chunks", ["job_description_id"])
    if postgres:
        op.execute(
            "CREATE INDEX ix_document_chunks_embedding ON document_chunks "
            "USING hnsw (embedding extensions.vector_cosine_ops)"
        )

    with op.batch_alter_table("ai_usage_events") as batch:
        batch.drop_constraint("ck_ai_usage_events_operation", type_="check")
        batch.create_check_constraint("ck_ai_usage_events_operation", _operations_check(NEW_OPERATIONS))


def downgrade() -> None:
    with op.batch_alter_table("ai_usage_events") as batch:
        batch.drop_constraint("ck_ai_usage_events_operation", type_="check")
        batch.create_check_constraint("ck_ai_usage_events_operation", _operations_check(OLD_OPERATIONS))

    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_document_chunks_embedding")
    op.drop_index("ix_document_chunks_job", table_name="document_chunks")
    op.drop_index("ix_document_chunks_candidate", table_name="document_chunks")
    op.drop_index("ix_document_chunks_cv", table_name="document_chunks")
    op.drop_table("document_chunks")
