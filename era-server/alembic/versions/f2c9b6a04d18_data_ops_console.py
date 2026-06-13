"""data-ops console tables (data_runs, admin_audit)

Revision ID: f2c9b6a04d18
Revises: d4f7c0a2b591
Create Date: 2026-06-13

Shared-cache Postgres tables backing the admin Data-Operations console:
- data_runs : one row per fetch run (cron or manual, dev or prod) — when it ran,
              trigger, status, rows, S3 path, error. Written by cron_run_logger.py
              and (later) the job worker; read by data_ops_route.py.
- admin_audit: append-only who-did-what log for the /api/admin/data/* surface.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'f2c9b6a04d18'
down_revision: Union[str, None] = 'd4f7c0a2b591'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'data_runs',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('job_type', sa.String(), nullable=False),
        sa.Column('status', sa.String(), nullable=False, server_default='queued'),
        sa.Column('trigger', sa.String(), nullable=True),
        sa.Column('host', sa.String(), nullable=True),
        sa.Column('env', sa.String(), nullable=True),
        sa.Column('triggered_by', sa.String(), nullable=True),
        sa.Column('triggered_by_email', sa.String(), nullable=True),
        sa.Column('params', postgresql.JSONB(), nullable=True),
        sa.Column('symbols_count', sa.Integer(), nullable=True),
        sa.Column('rows_fetched', sa.Integer(), nullable=True),
        sa.Column('rows_affected', sa.Integer(), nullable=True),
        sa.Column('s3_uploaded', sa.Boolean(), server_default=sa.false(), nullable=True),
        sa.Column('s3_path', sa.String(), nullable=True),
        sa.Column('changelog_path', sa.String(), nullable=True),
        sa.Column('log_excerpt', sa.Text(), nullable=True),
        sa.Column('log_path', sa.String(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('exit_code', sa.Integer(), nullable=True),
        sa.Column('queued_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cancel_requested', sa.Boolean(), server_default=sa.false(), nullable=True),
        sa.Column('worker_pid', sa.Integer(), nullable=True),
    )
    op.create_index('ix_data_runs_status', 'data_runs', ['status'])
    op.create_index('ix_data_runs_job_type', 'data_runs', ['job_type'])
    op.create_index('ix_data_runs_queued_at', 'data_runs', ['queued_at'])

    op.create_table(
        'admin_audit',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('actor', sa.String(), nullable=True),
        sa.Column('actor_email', sa.String(), nullable=True),
        sa.Column('action', sa.String(), nullable=True),
        sa.Column('method', sa.String(), nullable=True),
        sa.Column('endpoint', sa.String(), nullable=True),
        sa.Column('params_json', postgresql.JSONB(), nullable=True),
        sa.Column('result', sa.String(), nullable=True),
        sa.Column('ip', sa.String(), nullable=True),
        sa.Column('user_agent', sa.String(), nullable=True),
        sa.Column('ts', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_admin_audit_actor', 'admin_audit', ['actor'])
    op.create_index('ix_admin_audit_ts', 'admin_audit', ['ts'])


def downgrade() -> None:
    op.drop_index('ix_admin_audit_ts', table_name='admin_audit')
    op.drop_index('ix_admin_audit_actor', table_name='admin_audit')
    op.drop_table('admin_audit')
    op.drop_index('ix_data_runs_queued_at', table_name='data_runs')
    op.drop_index('ix_data_runs_job_type', table_name='data_runs')
    op.drop_index('ix_data_runs_status', table_name='data_runs')
    op.drop_table('data_runs')
