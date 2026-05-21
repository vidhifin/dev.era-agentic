#!/usr/bin/env python3
"""
Check ingested YouTube videos in era_docs.duckdb
Usage:
    python3 check_ingested_videos.py                 # All ingested videos
    python3 check_ingested_videos.py ITC              # Videos for ITC only
    python3 check_ingested_videos.py ITC RELIANCE    # Videos for multiple symbols
"""

import sys
import duckdb
from pathlib import Path

DB_PATH = Path(__file__).parent / "era_docs.duckdb"


def check_videos(symbols=None):
    """Check ingested videos in era_docs.duckdb."""
    if not DB_PATH.exists():
        print(f"❌ Database not found: {DB_PATH}")
        return
    
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    
    try:
        # First, show ALL documents (all doc types, all statuses)
        if symbols:
            placeholders = ",".join(["?" for _ in symbols])
            query = f"""
                SELECT 
                    dr.symbol,
                    dr.label,
                    dr.doc_type,
                    dr.doc_date,
                    dr.url,
                    COUNT(dc.chunk_id) as chunk_count,
                    dr.status
                FROM doc_registry dr
                LEFT JOIN doc_chunks dc ON dr.doc_id = dc.doc_id
                WHERE dr.symbol IN ({placeholders})
                GROUP BY dr.doc_id, dr.label, dr.doc_type, dr.symbol, dr.doc_date, dr.url, dr.status
                ORDER BY dr.symbol, dr.doc_date DESC
            """
            results = conn.execute(query, symbols).fetchall()
            print(f"\n📄 ALL Documents for {', '.join(symbols)}:\n")
        else:
            # All documents (any type, any status)
            query = """
                SELECT 
                    dr.symbol,
                    dr.label,
                    dr.doc_type,
                    dr.doc_date,
                    dr.url,
                    COUNT(dc.chunk_id) as chunk_count,
                    dr.status
                FROM doc_registry dr
                LEFT JOIN doc_chunks dc ON dr.doc_id = dc.doc_id
                GROUP BY dr.doc_id, dr.label, dr.doc_type, dr.symbol, dr.doc_date, dr.url, dr.status
                ORDER BY dr.symbol, dr.doc_date DESC
            """
            results = conn.execute(query).fetchall()
            print(f"\n📄 ALL Documents in database:\n")
        
        if not results:
            print("❌ No documents found in database.")
            return
        
        # Print formatted results
        print(f"{'Symbol':<10} {'Label':<40} {'Type':<15} {'Date':<12} {'Chunks':<8} {'Status':<15}")
        print("-" * 110)
        
        for symbol, label, doc_type, doc_date, url, chunk_count, status in results:
            # Truncate label if too long
            label_short = (label[:37] + "...") if label and len(label) > 40 else (label or "")
            print(f"{symbol:<10} {label_short:<40} {doc_type:<15} {(str(doc_date) or 'N/A'):<12} {chunk_count:<8} {status:<15}")
            if url:
                print(f"  └─ URL: {url}\n")
        
        print(f"\n✅ Total: {len(results)} document(s) in database")
        
        # Also show count breakdown by type and status
        print("\n📊 Breakdown by doc_type:")
        type_query = """
            SELECT doc_type, COUNT(*) as count, COUNT(DISTINCT symbol) as symbols
            FROM doc_registry
            GROUP BY doc_type
            ORDER BY count DESC
        """
        type_results = conn.execute(type_query).fetchall()
        for doc_type, count, symbols in type_results:
            print(f"  {doc_type:<15} {count:>3} docs across {symbols} symbols")
        
        print("\n📊 Breakdown by status:")
        status_query = """
            SELECT status, COUNT(*) as count
            FROM doc_registry
            GROUP BY status
            ORDER BY count DESC
        """
        status_results = conn.execute(status_query).fetchall()
        for status, count in status_results:
            print(f"  {status:<15} {count:>3} docs")
        
    except Exception as e:
        print(f"❌ Error: {e}")
    finally:
        conn.close()


def show_video_transcript(symbol, label_partial=None):
    """Show transcript excerpt from a specific video."""
    if not DB_PATH.exists():
        print(f"❌ Database not found: {DB_PATH}")
        return
    
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    
    try:
        query = """
            SELECT 
                dr.symbol,
                dr.label,
                dc.chunk_idx,
                SUBSTR(dc.text, 1, 300) as excerpt,
                dc.tokens
            FROM doc_registry dr
            JOIN doc_chunks dc ON dr.doc_id = dc.doc_id
            WHERE dr.symbol = ?
              AND dr.doc_type = 'audio'
              AND dr.status = 'ingested'
        """
        
        if label_partial:
            query += f" AND dr.label LIKE '%{label_partial}%'"
        
        query += " ORDER BY dr.doc_date DESC, dc.chunk_idx LIMIT 20"
        
        results = conn.execute(query, [symbol.upper()]).fetchall()
        
        if not results:
            print(f"❌ No transcript found for {symbol}")
            return
        
        print(f"\n📄 Transcript for {symbol}:\n")
        for symbol, label, chunk_idx, excerpt, tokens in results:
            print(f"[Chunk {chunk_idx}] {label}")
            print(f"  {excerpt}...\n")
        
    except Exception as e:
        print(f"❌ Error: {e}")
    finally:
        conn.close()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        if sys.argv[1].lower() == "--transcript":
            # Usage: python3 check_ingested_videos.py --transcript SYMBOL [label_partial]
            if len(sys.argv) < 3:
                print("Usage: python3 check_ingested_videos.py --transcript SYMBOL [label_partial]")
                sys.exit(1)
            symbol = sys.argv[2]
            label_partial = sys.argv[3] if len(sys.argv) > 3 else None
            show_video_transcript(symbol, label_partial)
        elif sys.argv[1].lower() == "--uploads":
            # Show user-uploaded documents/videos specifically
            conn = duckdb.connect(str(DB_PATH), read_only=True)
            try:
                print("\n📤 USER-UPLOADED Documents/Videos:\n")
                query = """
                    SELECT 
                        dr.symbol,
                        dr.label,
                        dr.doc_type,
                        dr.doc_date,
                        dr.filename,
                        COUNT(dc.chunk_id) as chunk_count,
                        dr.status,
                        dr.ingested_at
                    FROM doc_registry dr
                    LEFT JOIN doc_chunks dc ON dr.doc_id = dc.doc_id
                    WHERE dr.doc_type = 'user_upload'
                    GROUP BY dr.doc_id, dr.label, dr.doc_type, dr.symbol, dr.doc_date, dr.filename, dr.status, dr.ingested_at
                    ORDER BY dr.ingested_at DESC
                """
                results = conn.execute(query).fetchall()
                
                if not results:
                    print("❌ No user-uploaded documents found.")
                else:
                    print(f"{'Symbol':<10} {'Label':<40} {'Chunks':<8} {'Status':<12} {'Uploaded':<20}")
                    print("-" * 90)
                    for symbol, label, doc_type, doc_date, filename, chunk_count, status, ingested_at in results:
                        label_short = (label[:37] + "...") if label and len(label) > 40 else (label or "")
                        print(f"{symbol:<10} {label_short:<40} {chunk_count:<8} {status:<12} {str(ingested_at)[:19]:<20}")
                    print(f"\n✅ Total: {len(results)} user-uploaded document(s)")
            finally:
                conn.close()
        else:
            # Query specific symbols
            symbols = [s.upper() for s in sys.argv[1:]]
            check_videos(symbols)
    else:
        # All videos
        check_videos()
