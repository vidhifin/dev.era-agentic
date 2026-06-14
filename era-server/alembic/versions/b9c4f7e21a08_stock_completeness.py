"""per-stock data-completeness scores

Revision ID: b9c4f7e21a08
Revises: a3e8d1c5f742
Create Date: 2026-06-14

Shared-cache Postgres table backing the admin Completeness report. Full-replaced
each DQ run by check_stock_completeness in data_quality.py. Lives in era_prod
(CacheSessionLocal) — apply there for the report to work.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'b9c4f7e21a08'
down_revision: Union[str, None] = 'a3e8d1c5f742'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'stock_completeness',
        sa.Column('symbol', sa.String(), primary_key=True),
        sa.Column('score', sa.Float(), nullable=True),
        sa.Column('expected', sa.Integer(), nullable=True),
        sa.Column('present', sa.Integer(), nullable=True),
        sa.Column('missing_count', sa.Integer(), nullable=True),
        sa.Column('missing_json', postgresql.JSONB(), nullable=True),
        sa.Column('first_fy', sa.Integer(), nullable=True),
        sa.Column('last_active_fy', sa.Integer(), nullable=True),
        sa.Column('is_dead', sa.Boolean(), nullable=True),
        sa.Column('exchange', sa.String(), nullable=True),
        sa.Column('cap_category', sa.String(), nullable=True),
        sa.Column('computed_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_stock_completeness_score', 'stock_completeness', ['score'])
    op.create_index('ix_stock_completeness_missing_count', 'stock_completeness', ['missing_count'])
    op.create_index('ix_stock_completeness_is_dead', 'stock_completeness', ['is_dead'])
    op.create_index('ix_stock_completeness_exchange', 'stock_completeness', ['exchange'])
    op.create_index('ix_stock_completeness_cap_category', 'stock_completeness', ['cap_category'])


def downgrade() -> None:
    for ix in ('cap_category', 'exchange', 'is_dead', 'missing_count', 'score'):
        op.drop_index(f'ix_stock_completeness_{ix}', table_name='stock_completeness')
    op.drop_table('stock_completeness')
