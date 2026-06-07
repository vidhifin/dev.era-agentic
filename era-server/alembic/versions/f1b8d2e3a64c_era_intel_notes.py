"""add era_intel_notes (shared, day-cached ERA Intelligence notes)

Revision ID: f1b8d2e3a64c
Revises: e7c1a9d40f52
Create Date: 2026-06-07

Persists the ERA Intelligence equity note in the shared cache DB so it survives
restarts/deploys (was in-memory, re-generated ~20s on every deploy).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f1b8d2e3a64c'
down_revision: Union[str, None] = 'e7c1a9d40f52'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'era_intel_notes',
        sa.Column('symbol', sa.String(), nullable=False),
        sa.Column('gen_date', sa.String(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.PrimaryKeyConstraint('symbol'),
    )


def downgrade() -> None:
    op.drop_table('era_intel_notes')
