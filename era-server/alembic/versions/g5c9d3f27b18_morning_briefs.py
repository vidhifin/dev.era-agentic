"""morning_briefs — log of WhatsApp morning brief sends per user

Revision ID: g5c9d3f27b18
Revises: f4b8c2e16a07
Create Date: 2026-06-19

Stores every morning brief sent (or dry-run'd), keyed by user_id + sent_at.
Used to exclude recently-recommended tickers from future picks and for audit.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision: str = 'g5c9d3f27b18'
down_revision: Union[str, None] = 'f4b8c2e16a07'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS morning_briefs (
            id              BIGSERIAL PRIMARY KEY,
            user_id         VARCHAR NOT NULL,
            sent_at         TIMESTAMP DEFAULT now(),
            dna_label       VARCHAR,
            whatsapp_text   TEXT,
            picks           JSONB,
            channel         VARCHAR DEFAULT 'whatsapp',
            status          VARCHAR DEFAULT 'sent'
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_morning_briefs_user_id ON morning_briefs (user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_morning_briefs_sent_at ON morning_briefs (sent_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS morning_briefs")
