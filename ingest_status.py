"""
ingest_status.py — Quick status report for era_docs.duckdb ingestion.

Usage:
    python3 ingest_status.py                  # summary + per-company table
    python3 ingest_status.py --symbol WIPRO   # single company detail
    python3 ingest_status.py --failed         # only companies with failed docs
    python3 ingest_status.py --missing        # symbols in india_market.duckdb but not yet ingested
    python3 ingest_status.py --top 20         # show top N companies by chunk count
"""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

import duckdb

BASE_DIR       = Path(__file__).parent
DB_PATH        = BASE_DIR / "era_docs.duckdb"
INDIA_DB_PATH  = BASE_DIR.parent / "india_market.duckdb"


def connect(read_only=True):
    try:
        return duckdb.connect(str(DB_PATH), read_only=read_only)
    except duckdb.IOException:
        # DB is locked by batch_ingest.py — query a snapshot copy instead.
        # Use a fixed path (not tempfile.mktemp) so it overwrites itself and never accumulates.
        # Prefer SSD to avoid filling the Mac's internal drive; fall back to same dir as DB.
        ssd_tmp = Path("/Volumes/Crucial X9/era-agentic/.status_snapshot.duckdb")
        tmp = ssd_tmp if ssd_tmp.parent.exists() else DB_PATH.parent / ".status_snapshot.duckdb"
        shutil.copy2(str(DB_PATH), str(tmp))
        print("  ⚠  DB locked (batch running) — showing snapshot as of copy time\n")
        conn = duckdb.connect(str(tmp), read_only=True)
        # Register cleanup so the snapshot is deleted when the connection closes
        import atexit
        atexit.register(lambda: tmp.unlink(missing_ok=True))
        return conn


# ── Summary ───────────────────────────────────────────────────────────────────

def print_summary(conn):
    totals = conn.execute("""
        SELECT
            COUNT(DISTINCT symbol)                                    AS companies,
            COUNT(*)                                                  AS total_docs,
            SUM(CASE WHEN status='ingested' THEN 1 ELSE 0 END)       AS ingested,
            SUM(CASE WHEN status='failed'   THEN 1 ELSE 0 END)       AS failed,
            SUM(chunks)                                               AS total_chunks,
            SUM(pages)                                                AS total_pages,
            ROUND(SUM(chunks * 800) / 1e6, 2)                        AS est_embed_tokens_M,
            ROUND(SUM(chunks * 800) / 1e6 * 0.02, 4)                AS est_embed_cost_usd
        FROM doc_registry
    """).fetchone()

    by_type = conn.execute("""
        SELECT doc_type,
               COUNT(*)                                         AS docs,
               SUM(CASE WHEN status='ingested' THEN 1 ELSE 0 END) AS ok,
               SUM(CASE WHEN status='failed'   THEN 1 ELSE 0 END) AS fail,
               SUM(chunks)                                      AS chunks
        FROM doc_registry
        GROUP BY doc_type
        ORDER BY doc_type
    """).fetchall()

    print()
    print("═" * 60)
    print("  ERA DOCS — INGESTION STATUS")
    print("═" * 60)
    print(f"  Companies      : {totals[0]:>6,}")
    print(f"  Total docs     : {totals[1]:>6,}  (ingested={totals[2]:,}  failed={totals[3]:,})")
    print(f"  Total chunks   : {totals[4]:>6,}")
    print(f"  Total pages    : {totals[5]:>6,}")
    print(f"  Est. embed cost: ${totals[7]:.4f}  ({totals[6]:.2f}M tokens)")
    print()
    print(f"  {'Doc type':<20} {'Docs':>5} {'OK':>5} {'Fail':>5} {'Chunks':>8}")
    print(f"  {'─'*20} {'─'*5} {'─'*5} {'─'*5} {'─'*8}")
    for row in by_type:
        print(f"  {row[0]:<20} {row[1]:>5} {row[2]:>5} {row[3]:>5} {row[4]:>8,}")
    print("═" * 60)
    print()


# ── Per-company table ─────────────────────────────────────────────────────────

def print_company_table(conn, limit=None, failed_only=False):
    where = "WHERE status='failed'" if failed_only else ""
    lim   = f"LIMIT {limit}" if limit else ""

    rows = conn.execute(f"""
        SELECT
            symbol,
            COUNT(*)                                                AS docs,
            SUM(CASE WHEN status='ingested' THEN 1 ELSE 0 END)     AS ok,
            SUM(CASE WHEN status='failed'   THEN 1 ELSE 0 END)     AS fail,
            SUM(CASE WHEN doc_type='annual_report' THEN 1 ELSE 0 END) AS ar,
            SUM(CASE WHEN doc_type='concall'       THEN 1 ELSE 0 END) AS cc,
            SUM(CASE WHEN doc_type='corp_ann'      THEN 1 ELSE 0 END) AS ca,
            SUM(chunks)                                             AS chunks,
            MAX(ingested_at)::DATE                                  AS last_updated
        FROM doc_registry
        {where}
        GROUP BY symbol
        ORDER BY symbol
        {lim}
    """).fetchall()

    if not rows:
        print("  No records found.")
        return

    hdr = f"  {'Symbol':<15} {'Docs':>4} {'OK':>4} {'Fail':>4} {'AR':>3} {'CC':>3} {'CA':>3} {'Chunks':>7} {'Last updated'}"
    print(hdr)
    print("  " + "─" * (len(hdr) - 2))
    for r in rows:
        fail_flag = "  ⚠" if r[3] > 0 else ""
        print(f"  {r[0]:<15} {r[1]:>4} {r[2]:>4} {r[3]:>4} {r[4]:>3} {r[5]:>3} {r[6]:>3} {r[7]:>7,}  {r[8]}{fail_flag}")
    print()
    print(f"  Total: {len(rows)} companies shown")


# ── Single company detail ─────────────────────────────────────────────────────

def print_symbol_detail(conn, symbol: str):
    rows = conn.execute("""
        SELECT doc_type, fiscal_year, label, status, pages, chunks,
               error_msg, ingested_at::DATE
        FROM doc_registry
        WHERE symbol = ?
        ORDER BY doc_type, fiscal_year DESC NULLS LAST
    """, [symbol.upper()]).fetchall()

    if not rows:
        print(f"  No records for {symbol.upper()}")
        return

    chunk_total = conn.execute(
        "SELECT COUNT(*) FROM doc_chunks WHERE symbol = ?", [symbol.upper()]
    ).fetchone()[0]

    print()
    print(f"  Detail: {symbol.upper()}")
    print("  " + "─" * 70)
    print(f"  {'Type':<15} {'FY':>5} {'Status':<10} {'Pages':>5} {'Chunks':>6}  Label")
    print("  " + "─" * 70)
    for r in rows:
        err = f"  ERROR: {r[6][:50]}" if r[6] else ""
        print(f"  {r[0]:<15} {str(r[1] or ''):>5} {r[4]:<10} {r[3] or 0:>5} {r[5] or 0:>6}  {(r[2] or '')[:40]}{err}")
    print()
    print(f"  Chunks in doc_chunks table: {chunk_total:,}")
    print()


# ── Missing symbols ───────────────────────────────────────────────────────────

def print_missing(conn):
    if not INDIA_DB_PATH.exists():
        print("  india_market.duckdb not found — cannot compute missing list")
        return

    ind_conn  = duckdb.connect(str(INDIA_DB_PATH), read_only=True)
    all_syms  = {r[0] for r in ind_conn.execute("SELECT symbol FROM companies").fetchall()}
    ind_conn.close()

    done_syms = {r[0] for r in conn.execute(
        "SELECT DISTINCT symbol FROM doc_registry WHERE status='ingested'"
    ).fetchall()}

    missing = sorted(all_syms - done_syms)
    print(f"  {len(missing)} symbols in india_market.duckdb not yet ingested:")
    print()
    for i, s in enumerate(missing, 1):
        end = "\n" if i % 8 == 0 else "  "
        print(f"  {s:<12}", end=end)
    print()


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="ERA docs ingestion status")
    parser.add_argument("--symbol",  type=str, help="Show detail for one symbol")
    parser.add_argument("--failed",  action="store_true", help="Show only companies with failures")
    parser.add_argument("--missing", action="store_true", help="Show symbols not yet ingested")
    parser.add_argument("--top",     type=int, metavar="N", help="Show top N companies by symbol")
    args = parser.parse_args()

    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        sys.exit(1)

    conn = connect()

    print_summary(conn)

    if args.symbol:
        print_symbol_detail(conn, args.symbol)
    elif args.missing:
        print_missing(conn)
    elif args.failed:
        print(f"  Companies with failed docs:")
        print()
        print_company_table(conn, failed_only=True)
    else:
        label = f"Top {args.top}" if args.top else "All"
        print(f"  {label} companies:")
        print()
        print_company_table(conn, limit=args.top)

    conn.close()


if __name__ == "__main__":
    main()
