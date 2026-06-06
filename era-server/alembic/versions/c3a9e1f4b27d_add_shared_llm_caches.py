"""add shared LLM caches: news_summaries + gap_stories

Revision ID: c3a9e1f4b27d
Revises: b2f4a7c91d3e
Create Date: 2026-06-06

Migrates the two read-write DuckDB cache files (news_cache.duckdb,
gap_story_cache.duckdb) into Postgres. DuckDB allows only one writer process per
file, which broke once dev+prod API processes ran on one box. These tables are
deliberately SHARED across dev+prod (see db.engine.resolve_cache_url) so cached
LLM output computed in one environment is reused by the other.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c3a9e1f4b27d'
down_revision: Union[str, None] = 'b2f4a7c91d3e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'news_summaries',
        sa.Column('url_hash', sa.String(), nullable=False),
        sa.Column('article_url', sa.String(), nullable=False),
        sa.Column('headline', sa.String(), server_default='', nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('ticker', sa.String(), server_default='', nullable=False),
        sa.Column('sector', sa.String(), server_default='', nullable=False),
        sa.Column('model', sa.String(), server_default='', nullable=False),
        sa.Column('created_at', sa.String(), server_default=sa.func.now(), nullable=True),
        sa.Column('hit_count', sa.Integer(), server_default='1', nullable=False),
        sa.PrimaryKeyConstraint('url_hash'),
    )

    op.create_table(
        'gap_stories',
        sa.Column('symbol', sa.String(), nullable=False),
        sa.Column('numbers_hash', sa.String(), nullable=True),
        sa.Column('model', sa.String(), nullable=True),
        sa.Column('story_json', sa.Text(), nullable=True),
        sa.Column('computed_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.PrimaryKeyConstraint('symbol'),
    )


def downgrade() -> None:
    op.drop_table('gap_stories')
    op.drop_table('news_summaries')
