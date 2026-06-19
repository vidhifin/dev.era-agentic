"""rate_buckets — distributed per-source token bucket for the rate governor

Revision ID: e3a7b1d05f29
Revises: d2e6f0a91c34
Create Date: 2026-06-18

One row per source (nse/bse/screener/…); the rate governor (rate_governor.py)
does an atomic refill+decrement so the AGGREGATE request rate across the EC2 box
and Lambda stays within the configured limit. Lives in the shared cache DB
(era_prod). Idempotent (CREATE TABLE IF NOT EXISTS) so it can be applied
out-of-band during a prod freeze and re-run as a no-op on the next prod deploy.
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'e3a7b1d05f29'
down_revision: Union[str, None] = 'd2e6f0a91c34'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS rate_buckets (
            source     VARCHAR PRIMARY KEY,
            tokens     DOUBLE PRECISION NOT NULL DEFAULT 0,
            rate       DOUBLE PRECISION NOT NULL,
            burst      DOUBLE PRECISION NOT NULL,
            updated_at TIMESTAMPTZ DEFAULT now()
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS rate_buckets")
