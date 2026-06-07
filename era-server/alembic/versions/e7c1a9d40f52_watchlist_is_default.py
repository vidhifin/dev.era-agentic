"""add is_default to watchlists

Revision ID: e7c1a9d40f52
Revises: d4b8c2e6f019
Create Date: 2026-06-07

Lets a user mark one watchlist as their default (drives the sidebar widget).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e7c1a9d40f52'
down_revision: Union[str, None] = 'd4b8c2e6f019'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'watchlists',
        sa.Column('is_default', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    )


def downgrade() -> None:
    op.drop_column('watchlists', 'is_default')
