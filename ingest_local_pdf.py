#!/usr/bin/env python3
"""Delete all status='failed' docs from era_docs.duckdb."""

import duckdb
from pathlib import Path

DB_PATH = Path(__file__).parent / "era_docs.duckdb"


def main():
    conn = duckdb.connect(str(DB_PATH))

    rows = conn.execute(
        "SELECT doc_id, symbol, label FROM doc_registry WHERE status = 'failed'"
    ).fetchall()

    if not rows:
        print("No failed documents found.")
        conn.close()
        return

    print(f"Deleting {len(rows)} failed document(s)...")
    for doc_id, symbol, label in rows:
        conn.execute("DELETE FROM doc_chunks   WHERE doc_id = ?", [doc_id])
        conn.execute("DELETE FROM doc_registry WHERE doc_id = ?", [doc_id])
        print(f"  ✓ [{symbol}] {label}")

    conn.commit()
    conn.close()
    print("Done.")


if __name__ == "__main__":
    main()
