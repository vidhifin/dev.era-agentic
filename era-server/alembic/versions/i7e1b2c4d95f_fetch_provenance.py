"""fetch_provenance — per-datum last-fetch-attempt provenance (Data Health DH1)

Revision ID: i7e1b2c4d95f
Revises: h6d0a1f3c84b
Create Date: 2026-06-20

One row per (symbol, data_type, period): when we last tried to fetch it, via which
api/source, and the outcome. Powers the unified completeness view's "last tried …"
+ informed re-fetch. Lives in the shared cache DB. Additive + idempotent.
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'i7e1b2c4d95f'
down_revision: Union[str, None] = 'h6d0a1f3c84b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS fetch_provenance (
            symbol       VARCHAR NOT NULL,
            data_type    VARCHAR NOT NULL,
            period       VARCHAR NOT NULL,
            source       VARCHAR,
            api          VARCHAR,
            status       VARCHAR,
            rows         INTEGER,
            run_id       VARCHAR,
            attempted_at TIMESTAMPTZ DEFAULT now(),
            PRIMARY KEY (symbol, data_type, period)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_fetch_prov_symbol ON fetch_provenance (symbol)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_fetch_prov_status ON fetch_provenance (status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_fetch_prov_run ON fetch_provenance (run_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS fetch_provenance")
