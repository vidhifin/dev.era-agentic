"""add role to users

Revision ID: b7e3f1a9c204
Revises: a2d6c8b4e159
Create Date: 2026-06-07

Adds an access role ('customer' default, or 'admin') to users. Admins get
privileged features such as uploading / URL-ingesting Ticker documents.
Backfills existing rows to 'customer'. Extensible for future admin surfaces.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b7e3f1a9c204'
down_revision: Union[str, None] = 'a2d6c8b4e159'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'users',
        sa.Column('role', sa.String(), server_default='customer', nullable=False),
    )
    # Existing rows get the server_default; make it explicit for clarity.
    op.execute("UPDATE users SET role = 'customer' WHERE role IS NULL")


def downgrade() -> None:
    op.drop_column('users', 'role')
