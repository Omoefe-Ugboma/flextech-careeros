"""add processing claim columns

Adds a fencing token and claim time to cv_documents and
job_descriptions. A request that processes a record first claims it
with a conditional UPDATE (token IS NULL -> new token); every later
processing write requires that token, so duplicate or stale processing
can never overwrite newer data.

Both columns are nullable with no default, so existing rows are valid
unchanged (NULL = not currently claimed) and the upgrade does not
rewrite either table.

Revision ID: 7c2e9a41d5b3
Revises: 382d58197f0f
Create Date: 2026-12-12 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "7c2e9a41d5b3"
down_revision: Union[str, Sequence[str], None] = "382d58197f0f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TABLES = ("cv_documents", "job_descriptions")


def upgrade() -> None:
    """Upgrade schema."""
    for table in TABLES:
        op.add_column(
            table,
            sa.Column("processing_token", sa.String(length=32), nullable=True),
        )
        op.add_column(
            table,
            sa.Column(
                "processing_started_at",
                sa.DateTime(timezone=True),
                nullable=True,
            ),
        )


def downgrade() -> None:
    """Downgrade schema."""
    for table in TABLES:
        op.drop_column(table, "processing_started_at")
        op.drop_column(table, "processing_token")
