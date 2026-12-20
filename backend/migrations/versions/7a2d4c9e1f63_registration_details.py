"""registration details: names, organisation contact telephone and
duplicate-registration notice limits

Additive only: four new NULLable columns. No existing column, row or
constraint is changed, and existing rows keep NULL in every new column.

* users.full_name: the name given at registration.
* users.registration_notice_sent_at: when the address was last told
  that someone tried to register it again (at most one such notice per
  REGISTRATION_NOTICE_COOLDOWN_MINUTES).
* organizations.contact_phone: contact telephone given at registration.
* organizations.registration_notice_sent_at: as for users, for the
  organisation's registered email.

Revision ID: 7a2d4c9e1f63
Revises: 5c8e1f3a7b24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "7a2d4c9e1f63"
down_revision: Union[str, Sequence[str], None] = "5c8e1f3a7b24"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("full_name", sa.String(length=120), nullable=True))
    op.add_column("users", sa.Column("registration_notice_sent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("organizations", sa.Column("contact_phone", sa.String(length=40), nullable=True))
    op.add_column(
        "organizations",
        sa.Column("registration_notice_sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("organizations", "registration_notice_sent_at")
    op.drop_column("organizations", "contact_phone")
    op.drop_column("users", "registration_notice_sent_at")
    op.drop_column("users", "full_name")
