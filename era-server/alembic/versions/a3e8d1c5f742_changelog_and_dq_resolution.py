"""change-log entries + dq issue resolution fields

Revision ID: a3e8d1c5f742
Revises: f2c9b6a04d18
Create Date: 2026-06-14

changelog_entries: browsable before/after index for Data-Ops edits (durable CSV
archive lives in S3). Plus DqIssue resolution columns for upload-to-resolve.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a3e8d1c5f742'
down_revision: Union[str, None] = 'f2c9b6a04d18'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'changelog_entries',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('run_id', sa.String(), nullable=True),
        sa.Column('table_name', sa.String(), nullable=True),
        sa.Column('pk_json', sa.Text(), nullable=True),
        sa.Column('column_name', sa.String(), nullable=True),
        sa.Column('old_value', sa.Text(), nullable=True),
        sa.Column('new_value', sa.Text(), nullable=True),
        sa.Column('s3_path', sa.String(), nullable=True),
        sa.Column('reverted', sa.Boolean(), server_default=sa.false(), nullable=True),
        sa.Column('reverted_run_id', sa.String(), nullable=True),
        sa.Column('ts', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_changelog_entries_run_id', 'changelog_entries', ['run_id'])
    op.create_index('ix_changelog_entries_ts', 'changelog_entries', ['ts'])

    op.add_column('dq_issues', sa.Column('assigned_file_s3', sa.String(), nullable=True))
    op.add_column('dq_issues', sa.Column('resolution_note', sa.Text(), nullable=True))
    op.add_column('dq_issues', sa.Column('resolution_status', sa.String(), nullable=True))
    op.add_column('dq_issues', sa.Column('resolved_by', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('dq_issues', 'resolved_by')
    op.drop_column('dq_issues', 'resolution_status')
    op.drop_column('dq_issues', 'resolution_note')
    op.drop_column('dq_issues', 'assigned_file_s3')
    op.drop_index('ix_changelog_entries_ts', table_name='changelog_entries')
    op.drop_index('ix_changelog_entries_run_id', table_name='changelog_entries')
    op.drop_table('changelog_entries')
