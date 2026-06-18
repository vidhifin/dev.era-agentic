"""data_runs.lane — concurrency lane for the Data-Ops worker

Revision ID: d2e6f0a91c34
Revises: c1d5e9a73b46
Create Date: 2026-06-18

Adds `lane` to data_runs. The worker runs ONE in-flight job per WRITE lane
('india_write' = writes india_market.duckdb, 'docs_write' = writes era_docs.duckdb)
but runs the lanes CONCURRENTLY (different files → safe), plus an N-parallel
read-only 'compute' lane. Set at enqueue from the job spec's effective_lane; this
migration backfills existing rows by job_type. Lives in era_prod (CacheSessionLocal)
— apply there for the worker to claim by lane.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd2e6f0a91c34'
down_revision: Union[str, None] = 'c1d5e9a73b46'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('data_runs', sa.Column('lane', sa.String(), nullable=True))
    op.create_index('ix_data_runs_lane', 'data_runs', ['lane'])
    # Backfill so any existing QUEUED rows are still claimable under the new lanes.
    op.execute("""
        UPDATE data_runs SET lane = CASE
            WHEN job_type IN ('doc_ingest', 'docs_migrate') THEN 'docs_write'
            WHEN job_type = 'data_quality'                  THEN 'compute'
            ELSE 'india_write'
        END
        WHERE lane IS NULL
    """)


def downgrade() -> None:
    op.drop_index('ix_data_runs_lane', table_name='data_runs')
    op.drop_column('data_runs', 'lane')
