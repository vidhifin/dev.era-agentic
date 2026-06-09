"""add news detail fields (image_url, long_summary)

Revision ID: c8f2a3d91e47
Revises: b7e3f1a9c204
Create Date: 2026-06-08

Adds per-article image URL (captured during RSS parse) and a lazily-generated,
cached long-form analysis for the news detail page.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c8f2a3d91e47'
down_revision: Union[str, None] = 'b7e3f1a9c204'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('news_summaries', sa.Column('image_url', sa.String(), nullable=True))
    op.add_column('news_summaries', sa.Column('long_summary', sa.Text(), nullable=True))
    op.add_column('news_summaries', sa.Column('long_summary_at', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('news_summaries', 'long_summary_at')
    op.drop_column('news_summaries', 'long_summary')
    op.drop_column('news_summaries', 'image_url')
