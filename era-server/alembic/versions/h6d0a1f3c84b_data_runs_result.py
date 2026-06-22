"""data_runs.result — persist the full per-run job result for the admin detail view

Revision ID: h6d0a1f3c84b
Revises: a5c9d3f27b18
Create Date: 2026-06-20

Stores the job's --result-json (rows, docs_ok/failed/skipped, embed_cost, symbols, …)
so the Data-Ops detail shows WHAT a specific run did. Additive + idempotent
(ADD COLUMN IF NOT EXISTS) — safe to apply out-of-band to the shared cache DB.
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'h6d0a1f3c84b'
down_revision: Union[str, None] = 'a5c9d3f27b18'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE data_runs ADD COLUMN IF NOT EXISTS result JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE data_runs DROP COLUMN IF EXISTS result")
