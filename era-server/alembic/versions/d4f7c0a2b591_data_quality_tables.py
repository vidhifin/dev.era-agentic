"""data-quality panel tables (dq_runs, dq_issues)

Revision ID: d4f7c0a2b591
Revises: c8f2a3d91e47
Create Date: 2026-06-13

Shared-cache Postgres tables backing the admin Data-Quality panel. Written by
data_quality.py after each validation run (issue lifecycle: open → resolved with
timestamps); read by data_quality_route.py.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd4f7c0a2b591'
down_revision: Union[str, None] = 'c8f2a3d91e47'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'dq_runs',
        sa.Column('run_ts', sa.DateTime(timezone=True), primary_key=True),
        sa.Column('trigger', sa.String(), nullable=True),
        sa.Column('total', sa.Integer(), nullable=True),
        sa.Column('errors', sa.Integer(), nullable=True),
        sa.Column('warns', sa.Integer(), nullable=True),
        sa.Column('resolved', sa.Integer(), nullable=True),
    )
    op.create_table(
        'dq_issues',
        sa.Column('issue_key', sa.String(), primary_key=True),
        sa.Column('check_name', sa.String(), nullable=True),
        sa.Column('severity', sa.String(), nullable=True),
        sa.Column('scope', sa.String(), nullable=True),
        sa.Column('symbol', sa.String(), nullable=True),
        sa.Column('detail', sa.Text(), nullable=True),
        sa.Column('value', sa.Float(), nullable=True),
        sa.Column('status', sa.String(), nullable=False, server_default='open'),
        sa.Column('first_seen', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('last_seen', sa.DateTime(timezone=True), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_dq_issues_status', 'dq_issues', ['status'])
    op.create_index('ix_dq_issues_severity', 'dq_issues', ['severity'])


def downgrade() -> None:
    op.drop_index('ix_dq_issues_severity', table_name='dq_issues')
    op.drop_index('ix_dq_issues_status', table_name='dq_issues')
    op.drop_table('dq_issues')
    op.drop_table('dq_runs')
