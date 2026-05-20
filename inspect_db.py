import sqlite3
import json
import os

db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "era_user.db")

if not os.path.exists(db_path):
    print(f"Database not found at: {db_path}")
else:
    print(f"Found database at: {db_path}\n")
    con = sqlite3.connect(db_path, check_same_thread=False)

    # List all tables
    print("=== TABLES IN era_user.db ===\n")
    tables = con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()

    for table in tables:
        table_name = table[0]
        print(f"\nTABLE: {table_name}")
        print("-" * 70)

        # Get schema
        schema = con.execute(f"PRAGMA table_info({table_name})").fetchall()
        for col in schema:
            col_name, col_type = col[1], col[2]
            print(f"  {col_name:<30} {col_type}")

        # Get row count
        count = con.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
        print(f"\n  Row count: {count}")

        # Show sample data (first 3 rows)
        if count > 0:
            print(f"\n  Sample data (first 3 rows):")
            sample = con.execute(f"SELECT * FROM {table_name} LIMIT 3").fetchall()
            for i, row in enumerate(sample, 1):
                row_str = str(row)[:200]
                print(f"    Row {i}: {row_str}")
        else:
            print(f"  (empty table)")

    con.close()
    print("\n" + "="*70)

    # Full short-term memory messages
'''
    print("\n\n=== FULL SHORT-TERM MEMORY MESSAGES ===\n")
    con = sqlite3.connect(db_path, check_same_thread=False)
    rows = con.execute(
        "SELECT session_id, user_id, ticker, is_active, messages FROM era_short_term_memory ORDER BY created_at DESC LIMIT 3"
    ).fetchall()

    if rows:
        for sid, user, ticker, is_active, msgs_json in rows:
            msgs = json.loads(msgs_json)
            status = "ACTIVE" if is_active else "CLOSED"
            print(f"Session: {sid}")
            print(f"User: {user} | Ticker: {ticker} | Status: {status}")
            print(f"Messages: {len(msgs)}\n")
            for i, m in enumerate(msgs, 1):
                print(f"  [{i}] {m['role'].upper()}:")
                print(f"      {m['content']}\n")
            print("─" * 70 + "\n")
    else:
        print("(No sessions found)")

    con.close()

        # ── Full long-term memory summaries ────────────────────────────────────
        #print("\n\n=== FULL LONG-TERM MEMORY SUMMARIES ===\n")
        #con = sqlite3.connect(db_path, check_same_thread=False)
        #rows = con.execute(
         #   "SELECT id, session_id, user_id, ticker, summary, ended_at FROM era_long_term_memory ORDER BY ended_at DESC LIMIT 5"
        #).fetchall()

        #if rows:
            #for id, sid, user, ticker, summary, ended_at in rows:
               # print(f"LTM Record ID: {id}")
               # print(f"Session: {sid}")
               # print(f"User: {user} | Ticker: {ticker}")
               # print(f"Ended At: {ended_at}")
                # print(f"Summary:\n{summary}\n")
                # print("─" * 70 + "\n")
        #else:
            #print("(No long-term memory records found)")

        #con.close()
'''