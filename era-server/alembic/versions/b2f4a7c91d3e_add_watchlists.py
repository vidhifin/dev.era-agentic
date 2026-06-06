"""add watchlists + watchlist_stocks

Revision ID: b2f4a7c91d3e
Revises: f0b173f068a3
Create Date: 2026-06-06

Ports main's SQLite watchlist tables (era_user.db) into Postgres so the dev+prod
environments share them via RDS instead of writing local SQLite app data.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b2f4a7c91d3e'
down_revision: Union[str, None] = 'f0b173f068a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'watchlists',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('name', sa.String(), server_default='Watchlist 1', nullable=False),
        sa.Column('created_at', sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_watchlists_user_id'), 'watchlists', ['user_id'], unique=False)

    op.create_table(
        'watchlist_stocks',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('watchlist_id', sa.String(), nullable=False),
        sa.Column('symbol', sa.String(), nullable=False),
        sa.Column('added_at', sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(['watchlist_id'], ['watchlists.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('watchlist_id', 'symbol', name='uq_watchlist_symbol'),
    )
    op.create_index(
        op.f('ix_watchlist_stocks_watchlist_id'), 'watchlist_stocks', ['watchlist_id'], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_watchlist_stocks_watchlist_id'), table_name='watchlist_stocks')
    op.drop_table('watchlist_stocks')
    op.drop_index(op.f('ix_watchlists_user_id'), table_name='watchlists')
    op.drop_table('watchlists')
