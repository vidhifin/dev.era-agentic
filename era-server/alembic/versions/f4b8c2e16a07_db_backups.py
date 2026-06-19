"""db_backups — manifest of versioned DuckDB snapshots in S3

Revision ID: f4b8c2e16a07
Revises: e3a7b1d05f29
Create Date: 2026-06-18

Browsable + restorable index for the Admin DB & Backup console (Step 13). One row
per snapshot; the file lives at s3://<bucket>/backups/<db>/<db>_<ts>.duckdb. Lives
in the shared cache DB (era_prod). Idempotent (CREATE TABLE / INDEX IF NOT EXISTS)
so it can be applied out-of-band during a prod freeze and re-run as a no-op later.
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'f4b8c2e16a07'
down_revision: Union[str, None] = 'e3a7b1d05f29'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS db_backups (
            id          SERIAL PRIMARY KEY,
            db          VARCHAR NOT NULL,
            env         VARCHAR NOT NULL,
            s3_bucket   VARCHAR NOT NULL,
            s3_key      VARCHAR NOT NULL UNIQUE,
            size_bytes  BIGINT,
            sha256      VARCHAR,
            note        TEXT,
            created_by  VARCHAR,
            run_id      VARCHAR,
            created_at  TIMESTAMPTZ DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_db_backups_db ON db_backups (db)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_db_backups_env ON db_backups (env)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_db_backups_run_id ON db_backups (run_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_db_backups_created_at ON db_backups (created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS db_backups")
