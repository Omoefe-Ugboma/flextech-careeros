"""add processing attempts

Counts the processing attempts started for a record's current content
(1 = the initial run). Crash recovery may start attempts 2..max; when
the last allowed attempt is abandoned, the record is finally failed
instead of being retried forever.

NOT NULL with a constant server default of 0: existing rows get 0, and
on PostgreSQL 11+ the column is added without rewriting the table.

Revision ID: b5d18e6c3a90
Revises: 7c2e9a41d5b3
Create Date: 2026-12-12 21:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b5d18e6c3a90"
down_revision: Union[str, Sequence[str], None] = "7c2e9a41d5b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TABLES = ("cv_documents", "job_descriptions")


def upgrade() -> None:
    """Upgrade schema."""
    for table in TABLES:
        op.add_column(
            table,
            sa.Column(
                "processing_attempts",
                sa.Integer(),
                server_default="0",
                nullable=False,
            ),
        )


def downgrade() -> None:
    """Downgrade schema."""
    for table in TABLES:
        op.drop_column(table, "processing_attempts")
