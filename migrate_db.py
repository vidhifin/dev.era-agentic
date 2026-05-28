"""
migrate_db.py
=============
Migrates tables from the root era_user.db into era-server/era_user.db.

- Tables missing user_id get the column added (DEFAULT 'default') in the destination.
- Existing rows are copied with user_id='default'.
- Tables already present in the server db (chat_sessions, chat_messages, user_profiles)
  are skipped entirely.
- Run once; re-running is safe (INSERT OR IGNORE).
"""

import sqlite3
import os
import json
from pathlib import Path

ROOT_DIR   = Path(__file__).parent                       # era-agentic/era-agentic/
ROOT_DB    = ROOT_DIR / "era_user.db"
SERVER_DB  = ROOT_DIR / "era-server" / "era_user.db"

# Tables that already exist in the server db — never touch these.
SKIP_TABLES = {"chat_sessions", "chat_messages", "user_profiles"}

# Tables from the root db that are MISSING user_id — add it in destination.
TABLES_WITHOUT_USER_ID = {
    "era_conversations",
    "era_stock_views",
    "era_portfolio_snapshots",
    "era_user_profile",
}


def get_tables(con: sqlite3.Connection) -> list[str]:
    rows = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    return [r[0] for r in rows]


def get_create_stmt(con: sqlite3.Connection, table: str) -> str:
    row = con.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", [table]
    ).fetchone()
    return row[0] if row else None


def get_columns(con: sqlite3.Connection, table: str) -> list[str]:
    rows = con.execute(f"PRAGMA table_info({table})").fetchall()
    return [r[1] for r in rows]


def migrate():
    if not ROOT_DB.exists():
        print(f"[SKIP] Root DB not found: {ROOT_DB}")
        return

    print(f"Source : {ROOT_DB}")
    print(f"Dest   : {SERVER_DB}")
    print()

    src = sqlite3.connect(str(ROOT_DB))
    dst = sqlite3.connect(str(SERVER_DB))
    dst.execute("PRAGMA journal_mode=WAL")

    src_tables = get_tables(src)
    dst_tables = set(get_tables(dst))

    for table in src_tables:
        if table in SKIP_TABLES:
            print(f"[SKIP]    {table}  (already owned by server db)")
            continue

        needs_user_id = table in TABLES_WITHOUT_USER_ID

        # ── Create table in destination if absent ──────────────────────────
        if table not in dst_tables:
            create_sql = get_create_stmt(src, table)
            if not create_sql:
                print(f"[WARN]    {table}  no CREATE SQL found — skipping")
                continue

            if needs_user_id:
                # Inject user_id column into the CREATE statement.
                # Strategy: add it right after the opening parenthesis.
                # The original CREATE TABLE foo (\n    col1 ...) becomes:
                # CREATE TABLE foo (\n    user_id TEXT DEFAULT 'default',\n    col1 ...)
                paren_idx = create_sql.index("(")
                create_sql = (
                    create_sql[: paren_idx + 1]
                    + "\n    user_id TEXT DEFAULT 'default',"
                    + create_sql[paren_idx + 1 :]
                )

            dst.execute(create_sql)
            dst.commit()
            print(f"[CREATE]  {table}{'  (+user_id)' if needs_user_id else ''}")
        else:
            # Table exists — make sure user_id column is present if needed
            if needs_user_id:
                dst_cols = get_columns(dst, table)
                if "user_id" not in dst_cols:
                    dst.execute(
                        f"ALTER TABLE {table} ADD COLUMN user_id TEXT DEFAULT 'default'"
                    )
                    dst.commit()
                    print(f"[ALTER]   {table}  added user_id column")

        # ── Copy rows ──────────────────────────────────────────────────────
        src_cols = get_columns(src, table)
        rows = src.execute(f"SELECT * FROM {table}").fetchall()

        if not rows:
            print(f"[EMPTY]   {table}  (0 rows)")
            continue

        if needs_user_id:
            dst_cols_now = get_columns(dst, table)
            # Build INSERT with user_id='default' for rows that don't have it
            placeholders = ", ".join(["?"] * (len(src_cols) + 1))
            col_list = "user_id, " + ", ".join(src_cols)
            insert_sql = (
                f"INSERT OR IGNORE INTO {table} ({col_list}) VALUES ({placeholders})"
            )
            data = [("default",) + tuple(r) for r in rows]
        else:
            placeholders = ", ".join(["?"] * len(src_cols))
            col_list = ", ".join(src_cols)
            insert_sql = (
                f"INSERT OR IGNORE INTO {table} ({col_list}) VALUES ({placeholders})"
            )
            data = [tuple(r) for r in rows]

        dst.executemany(insert_sql, data)
        dst.commit()
        print(f"[COPY]    {table}  {len(rows)} rows -> dest")

    src.close()
    dst.close()
    print()
    print("Migration complete.")


if __name__ == "__main__":
    migrate()
