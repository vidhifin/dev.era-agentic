"""morning_briefs — no-op fixup (restores chain after g5c9d3f27b18 was re-added)

Revision ID: a5c9d3f27b18
Revises: g5c9d3f27b18
Create Date: 2026-06-19
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'a5c9d3f27b18'
down_revision: Union[str, None] = 'g5c9d3f27b18'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass  # table created by g5c9d3f27b18; this migration just fixes the chain


def downgrade() -> None:
    pass
