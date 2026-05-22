#!/usr/bin/env python3
"""
Check failed document ingestions in era_docs.duckdb
"""

import duckdb
from pathlib import Path

DB_PATH = Path(__file__).parent / "era_docs.duckdb"


def check_failed_docs():
    """Show all failed document ingestions with error messages."""
    if not DB_PATH.exists():
        print(f"❌ Database not found: {DB_PATH}")
        return
    
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    
    try:
        query = """
            SELECT 
                doc_id,
                symbol,
                label,
                doc_type,
                status,
                error_msg,
                ingested_at
            FROM doc_registry
            WHERE status = 'failed'
            ORDER BY ingested_at DESC
        """
        
        results = conn.execute(query).fetchall()
        
        if not results:
            print("✅ No failed documents.")
            return
        
        print(f"\n❌ Failed Document Ingestions ({len(results)} total):\n")
        print(f"{'Symbol':<10} {'Label':<40} {'Doc Type':<15} {'Error':<60}")
        print("-" * 130)
        
        for doc_id, symbol, label, doc_type, status, error_msg, ingested_at in results:
            label_short = (label[:37] + "...") if label and len(label) > 40 else (label or "")
            error_short = (error_msg[:57] + "...") if error_msg and len(error_msg) > 60 else (error_msg or "Unknown error")
            print(f"{symbol:<10} {label_short:<40} {doc_type:<15} {error_short:<60}")
            print(f"  └─ Full error: {error_msg}\n")
        
    except Exception as e:
        print(f"❌ Query error: {e}")
    finally:
        conn.close()


if __name__ == "__main__":
    check_failed_docs()
