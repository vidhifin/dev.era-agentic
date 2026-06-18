"""data_runs.priority — queue priority for the Data-Ops worker

Revision ID: c1d5e9a73b46
Revises: b9c4f7e21a08
Create Date: 2026-06-17

Adds an integer `priority` to data_runs. The single per-env worker claims the
highest-priority queued row first, then FIFO (queued_at) within a priority — so a
daily cron or urgent ad-hoc job jumps ahead of a long, low-priority bulk backfill
(it still waits for the one currently-running job; a running job is never preempted).
Convention: interactive/cron = 100 (default), bulk backfills = 10, urgent = 200.
Lives in era_prod (CacheSessionLocal).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c1d5e9a73b46'
down_revision: Union[str, None] = 'b9c4f7e21a08'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Idempotent (IF NOT EXISTS): data_runs lives in the SHARED era_prod cache DB,
    # so this column may be applied to era_prod out-of-band during a prod freeze;
    # a later prod `alembic upgrade head` must then be a clean no-op.
    op.execute("ALTER TABLE data_runs ADD COLUMN IF NOT EXISTS priority INTEGER NOT NULL DEFAULT 100")
    op.execute("CREATE INDEX IF NOT EXISTS ix_data_runs_priority ON data_runs (priority)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_data_runs_priority")
    op.execute("ALTER TABLE data_runs DROP COLUMN IF EXISTS priority")
