"""add refresh token families

Phase 3.7, authentication reliability: refresh-token families.

* refresh_token_families: one row per sign-in session. It is the lock
  for every refresh, logout and password reset of that session, and it
  holds the session's absolute expiry and its revocation.
* refresh_tokens gains family_id, parent_id, state and the
  confirmed_at / rotated_at / superseded_at timestamps. A partial
  unique index allows at most one active token per family.

Backfill (set-based, the same statements on PostgreSQL and SQLite):
every existing token becomes its own family, using the token's id as
the family id. The migration time is captured once.

* A valid token (not revoked, idle expiry in the future) becomes the
  active token of a live family whose absolute expiry is the migration
  time + 30 days. Its own idle expiry is left unchanged, so no existing
  session is shortened.
* An invalid token (revoked or expired) becomes rotated, with
  is_revoked = true, in a family revoked at the migration time with the
  reason 'migrated'. It stays invalid.

Downgrade: pending tokens are revoked first, because the pre-family
code accepts any unrevoked token. The remaining unrevoked tokens are
active tokens of live families, which the old code handles as before.

The two schemas are not compatible across versions: stop the
application, migrate, then start the matching code.

Revision ID: e7a99196dc73
Revises: e6505354ac56
Create Date: 2026-12-15 12:00:00.000000

"""
from datetime import datetime, timedelta, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7a99196dc73'
down_revision: Union[str, Sequence[str], None] = 'e6505354ac56'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Absolute lifetime given to sessions migrated from existing valid
# tokens, counted from the migration (REFRESH_FAMILY_MAX_DAYS default).
MIGRATED_FAMILY_DAYS = 30

FAMILY_REVOKED_REASON_CHECK = 'ck_refresh_token_families_revoked_reason'
FAMILY_REVOKED_REASON_SQL = (
    "revoked_reason IS NULL OR revoked_reason IN ("
    "'logout', 'reuse_rotated', 'reuse_superseded', 'reuse_stale_parent', "
    "'password_reset', 'user_inactive', 'migrated')"
)

TOKEN_STATE_CHECK = 'ck_refresh_tokens_state'
TOKEN_STATE_SQL = "state IN ('pending', 'active', 'rotated', 'superseded')"

FAMILY_FK = 'fk_refresh_tokens_family_id'
PARENT_FK = 'fk_refresh_tokens_parent_id'

ONE_ACTIVE_INDEX = 'uq_refresh_tokens_one_active_per_family'
ONE_ACTIVE_WHERE = sa.text("state = 'active'")
PARENT_STATE_INDEX = 'ix_refresh_tokens_parent_id_state'


def _migration_time(bind) -> datetime:
    """The migration time, captured once and used for every row."""
    if bind.dialect.name == 'postgresql':
        return bind.execute(sa.text('SELECT now()')).scalar_one()
    # SQLite (development and tests): stored timestamps are UTC.
    return datetime.now(timezone.utc)


def _backfill(bind) -> None:
    tokens = sa.table(
        'refresh_tokens',
        sa.column('id', sa.Integer),
        sa.column('user_id', sa.Integer),
        sa.column('family_id', sa.Integer),
        sa.column('state', sa.String),
        sa.column('expires_at', sa.DateTime(timezone=True)),
        sa.column('is_revoked', sa.Boolean),
        sa.column('created_at', sa.DateTime(timezone=True)),
        sa.column('confirmed_at', sa.DateTime(timezone=True)),
    )
    families = sa.table(
        'refresh_token_families',
        sa.column('id', sa.Integer),
        sa.column('user_id', sa.Integer),
        sa.column('created_at', sa.DateTime(timezone=True)),
        sa.column('absolute_expires_at', sa.DateTime(timezone=True)),
        sa.column('revoked_at', sa.DateTime(timezone=True)),
        sa.column('revoked_reason', sa.String),
    )

    migrated_at = _migration_time(bind)
    migrated = sa.bindparam(
        'migrated_at', migrated_at, type_=sa.DateTime(timezone=True)
    )
    absolute = sa.bindparam(
        'absolute_expires_at',
        migrated_at + timedelta(days=MIGRATED_FAMILY_DAYS),
        type_=sa.DateTime(timezone=True),
    )
    valid = sa.and_(
        tokens.c.is_revoked == sa.false(),
        tokens.c.expires_at > migrated,
    )

    # One family per existing token; the family id is the token id.
    bind.execute(
        families.insert().from_select(
            ['id', 'user_id', 'created_at', 'absolute_expires_at',
             'revoked_at', 'revoked_reason'],
            sa.select(
                tokens.c.id,
                tokens.c.user_id,
                tokens.c.created_at,
                sa.case((valid, absolute), else_=migrated),
                sa.case((valid, sa.null()), else_=migrated),
                sa.case((valid, sa.null()), else_=sa.literal('migrated')),
            ),
        )
    )

    if bind.dialect.name == 'postgresql':
        # Explicit ids were inserted: move the sequence past them.
        bind.execute(sa.text(
            "SELECT setval(pg_get_serial_sequence('refresh_token_families', 'id'), "
            "COALESCE((SELECT MAX(id) FROM refresh_token_families), 0) + 1, false)"
        ))

    # Idle expiry (expires_at) is deliberately left unchanged.
    bind.execute(
        tokens.update().values(
            family_id=tokens.c.id,
            state=sa.case((valid, sa.literal('active')), else_=sa.literal('rotated')),
            confirmed_at=sa.case((valid, tokens.c.created_at), else_=sa.null()),
            is_revoked=sa.case((valid, sa.false()), else_=sa.true()),
        )
    )


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'refresh_token_families',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('absolute_expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revoked_reason', sa.String(length=32), nullable=True),
        sa.CheckConstraint(FAMILY_REVOKED_REASON_SQL, name=FAMILY_REVOKED_REASON_CHECK),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_refresh_token_families_id'), 'refresh_token_families', ['id'], unique=False)
    op.create_index(op.f('ix_refresh_token_families_user_id'), 'refresh_token_families', ['user_id'], unique=False)

    # New columns, nullable until the backfill has filled them.
    with op.batch_alter_table('refresh_tokens') as batch:
        batch.add_column(sa.Column('family_id', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('parent_id', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('state', sa.String(length=16), nullable=True))
        batch.add_column(sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column('rotated_at', sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column('superseded_at', sa.DateTime(timezone=True), nullable=True))

    _backfill(op.get_bind())

    with op.batch_alter_table('refresh_tokens') as batch:
        batch.alter_column('family_id', existing_type=sa.Integer(), nullable=False)
        batch.alter_column('state', existing_type=sa.String(length=16), nullable=False)
        batch.create_foreign_key(
            FAMILY_FK, 'refresh_token_families', ['family_id'], ['id'], ondelete='CASCADE'
        )
        batch.create_foreign_key(
            PARENT_FK, 'refresh_tokens', ['parent_id'], ['id'], ondelete='SET NULL'
        )
        batch.create_check_constraint(TOKEN_STATE_CHECK, TOKEN_STATE_SQL)

    op.create_index(op.f('ix_refresh_tokens_family_id'), 'refresh_tokens', ['family_id'], unique=False)
    op.create_index(PARENT_STATE_INDEX, 'refresh_tokens', ['parent_id', 'state'], unique=False)
    op.create_index(
        ONE_ACTIVE_INDEX,
        'refresh_tokens',
        ['family_id'],
        unique=True,
        postgresql_where=ONE_ACTIVE_WHERE,
        sqlite_where=ONE_ACTIVE_WHERE,
    )


def downgrade() -> None:
    """Downgrade schema."""
    # The pre-family code accepts any unrevoked token: revoke pending
    # tokens first, so each session keeps a single valid token.
    op.execute(
        sa.text("UPDATE refresh_tokens SET is_revoked = :revoked WHERE state = 'pending'")
        .bindparams(sa.bindparam('revoked', True, type_=sa.Boolean))
    )

    op.drop_index(
        ONE_ACTIVE_INDEX,
        table_name='refresh_tokens',
        postgresql_where=ONE_ACTIVE_WHERE,
        sqlite_where=ONE_ACTIVE_WHERE,
    )
    op.drop_index(PARENT_STATE_INDEX, table_name='refresh_tokens')
    op.drop_index(op.f('ix_refresh_tokens_family_id'), table_name='refresh_tokens')

    with op.batch_alter_table('refresh_tokens') as batch:
        batch.drop_constraint(TOKEN_STATE_CHECK, type_='check')
        batch.drop_constraint(PARENT_FK, type_='foreignkey')
        batch.drop_constraint(FAMILY_FK, type_='foreignkey')
        batch.drop_column('superseded_at')
        batch.drop_column('rotated_at')
        batch.drop_column('confirmed_at')
        batch.drop_column('state')
        batch.drop_column('parent_id')
        batch.drop_column('family_id')

    op.drop_index(op.f('ix_refresh_token_families_user_id'), table_name='refresh_token_families')
    op.drop_index(op.f('ix_refresh_token_families_id'), table_name='refresh_token_families')
    op.drop_table('refresh_token_families')
