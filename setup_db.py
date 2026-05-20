"""
setup_db.py — Creates all ERA user tables in SQLite (era_user.db).

Run once to initialise:
    python setup_db.py
"""

import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "era_user.db")


def create_tables(db_path: str = DB_PATH):
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA journal_mode=WAL")

    con.executescript("""
        CREATE TABLE IF NOT EXISTS era_conversations (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            ts            TEXT DEFAULT (datetime('now')),
            ticker        TEXT,
            question      TEXT,
            answer        TEXT,
            question_type TEXT,
            sentiment     TEXT
        );

        CREATE TABLE IF NOT EXISTS era_stock_views (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            ts      TEXT DEFAULT (datetime('now')),
            ticker  TEXT,
            held    INTEGER,
            price   REAL,
            session TEXT
        );

        CREATE TABLE IF NOT EXISTS era_portfolio_snapshots (
            snapshot_date  TEXT PRIMARY KEY,
            holdings_json  TEXT,
            total_value    REAL,
            total_invested REAL,
            total_pnl_pct  REAL
        );

        CREATE TABLE IF NOT EXISTS era_user_profile (
            trait      TEXT PRIMARY KEY,
            value      TEXT,
            confidence REAL,
            evidence   TEXT,
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS era_short_term_memory (
            session_id            TEXT PRIMARY KEY,
            user_id               TEXT NOT NULL,
            ticker                TEXT NOT NULL DEFAULT '',
            messages              TEXT NOT NULL DEFAULT '[]',
            is_active             INTEGER NOT NULL DEFAULT 1,
            created_at            TEXT NOT NULL,
            last_message_at       TEXT NOT NULL,
            ended_at              TEXT,
            message_count         INTEGER NOT NULL DEFAULT 0,
            summarization_status  TEXT DEFAULT 'idle'
        );

        CREATE TABLE IF NOT EXISTS era_long_term_memory (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id    TEXT NOT NULL,
            ticker     TEXT NOT NULL DEFAULT '',
            session_id TEXT NOT NULL,
            summary    TEXT NOT NULL,
            ended_at   TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS era_suggested_questions (
            session_id         TEXT PRIMARY KEY,
            user_id            TEXT NOT NULL,
            ticker             TEXT NOT NULL DEFAULT '',
            questions          TEXT NOT NULL DEFAULT '[]',
            generated_at_count INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS user_stock_context (
            user_id         TEXT NOT NULL DEFAULT 'default',
            ticker          TEXT NOT NULL,
            buy_price       REAL,
            quantity        INTEGER,
            buy_date        TEXT,
            thesis          TEXT,
            time_horizon    TEXT,
            vs_peers_reason TEXT,
            holding_status  TEXT DEFAULT 'unknown',
            notes           TEXT,
            updated_at      TEXT,
            PRIMARY KEY (user_id, ticker)
        );

        CREATE TABLE IF NOT EXISTS user_search_history (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id      TEXT NOT NULL DEFAULT 'default',
            ticker       TEXT,
            viewed_at    TEXT,
            hour_of_day  INTEGER,
            session_date TEXT
        );
    """)

    con.commit()
    con.close()
    print(f"All ERA tables created in {db_path}")


if __name__ == "__main__":
    create_tables()
