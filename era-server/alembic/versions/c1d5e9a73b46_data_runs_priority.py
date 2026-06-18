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
    op.add_column(
        'data_runs',
        sa.Column('priority', sa.Integer(), nullable=False, server_default='100'),
    )
    # Speeds the worker's claim ORDER BY priority DESC, queued_at.
    op.create_index('ix_data_runs_priority', 'data_runs', ['priority'])


def downgrade() -> None:
    op.drop_index('ix_data_runs_priority', table_name='data_runs')
    op.drop_column('data_runs', 'priority')
