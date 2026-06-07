"""add valuation_cache (shared, company-level cached valuations)

Revision ID: a2d6c8b4e159
Revises: f1b8d2e3a64c
Create Date: 2026-06-07

Caches the (expensive) company valuation in the shared DB so it's computed once
per company per assumptions-set and served instantly to all users; invalidated
when the company's financials change (fin_stamp).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a2d6c8b4e159'
down_revision: Union[str, None] = 'f1b8d2e3a64c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'valuation_cache',
        sa.Column('symbol', sa.String(), nullable=False),
        sa.Column('assumptions_key', sa.String(), nullable=False),
        sa.Column('result_json', sa.Text(), nullable=True),
        sa.Column('fin_stamp', sa.String(), nullable=True),
        sa.Column('name', sa.String(), nullable=True),
        sa.Column('verdict', sa.String(), nullable=True),
        sa.Column('iv', sa.Float(), nullable=True),
        sa.Column('upside', sa.Float(), nullable=True),
        sa.Column('computed_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.PrimaryKeyConstraint('symbol', 'assumptions_key'),
    )
    op.create_index('ix_valuation_cache_computed_at', 'valuation_cache', ['computed_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_valuation_cache_computed_at', table_name='valuation_cache')
    op.drop_table('valuation_cache')
