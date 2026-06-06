"""unified news pipeline: extend news_summaries + news_stock_links + news_ingest_log

Revision ID: d4b8c2e6f019
Revises: c3a9e1f4b27d
Create Date: 2026-06-06

Backs the unified news pipeline: every article is fetched once and analyzed once
(deduped by url_hash + normalized title_key) in batched LLM passes; the result —
summary, theme, impact, timeframe, insight, tags — is stored in news_summaries,
and articles are linked to NSE stocks (with a per-stock impact direction) via
news_stock_links. news_ingest_log tracks per-symbol last-attempt time for the
lazy 6h TTL.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'd4b8c2e6f019'
down_revision: Union[str, None] = 'c3a9e1f4b27d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── Extend news_summaries with the unified-pipeline fields ──────────────────
    op.add_column('news_summaries', sa.Column('source', sa.String(), nullable=True))
    op.add_column('news_summaries', sa.Column('theme', sa.String(), nullable=True))
    op.add_column('news_summaries', sa.Column('impact', sa.String(), nullable=True))
    op.add_column('news_summaries', sa.Column('timeframe', sa.String(), nullable=True))
    op.add_column('news_summaries', sa.Column('insight', sa.Text(), nullable=True))
    op.add_column('news_summaries', sa.Column('scope', sa.String(), nullable=True))
    op.add_column('news_summaries', sa.Column('pub_date', sa.String(), nullable=True))
    op.add_column('news_summaries', sa.Column('tags', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('news_summaries', sa.Column('title_key', sa.String(), nullable=True))
    op.create_index('ix_news_summaries_scope', 'news_summaries', ['scope'], unique=False)
    op.create_index('ix_news_summaries_title_key', 'news_summaries', ['title_key'], unique=False)

    # ── news_stock_links ────────────────────────────────────────────────────────
    op.create_table(
        'news_stock_links',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('url_hash', sa.String(), nullable=False),
        sa.Column('symbol', sa.String(), nullable=False),
        sa.Column('relevance', sa.String(), nullable=True),
        sa.Column('impact', sa.String(), nullable=True),
        sa.Column('impact_score', sa.Float(), nullable=True),
        sa.Column('created_at', sa.String(), server_default=sa.func.now(), nullable=True),
        sa.ForeignKeyConstraint(['url_hash'], ['news_summaries.url_hash'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('url_hash', 'symbol', name='uq_news_stock'),
    )
    op.create_index('ix_news_stock_links_symbol', 'news_stock_links', ['symbol'], unique=False)

    # ── news_ingest_log ───────────────────────────────────────────────────────--
    op.create_table(
        'news_ingest_log',
        sa.Column('symbol', sa.String(), nullable=False),
        sa.Column('scope', sa.String(), nullable=True),
        sa.Column('last_attempt_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.PrimaryKeyConstraint('symbol'),
    )


def downgrade() -> None:
    op.drop_table('news_ingest_log')
    op.drop_index('ix_news_stock_links_symbol', table_name='news_stock_links')
    op.drop_table('news_stock_links')
    op.drop_index('ix_news_summaries_title_key', table_name='news_summaries')
    op.drop_index('ix_news_summaries_scope', table_name='news_summaries')
    for col in ('title_key', 'tags', 'pub_date', 'scope', 'insight', 'timeframe', 'impact', 'theme', 'source'):
        op.drop_column('news_summaries', col)
