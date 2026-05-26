"""
check_promise_status.py — Full status check for batch_promise_score run.

Checks:
  1. Is the batch process still running?
  2. Local DB — how many companies scored, cost, verdicts
  3. Which companies are NOT done and why
  4. S3 — last upload time and file size
  5. EC2 — how many companies are live

Run from era-agentic/:
    python3 check_promise_status.py
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb

DB_PATH  = Path(__file__).parent / "era_docs.duckdb"
SNAP     = Path("/Volumes/Crucial X9/era-agentic/.status_check_snap.duckdb")
SNAP_WAL = Path(str(SNAP) + ".wal")

S3_BUCKET = "era-market-db"
S3_KEY    = "era_docs.duckdb"
EC2_HOST  = "ubuntu@13.204.77.2"
EC2_KEY   = str(Path("~/Downloads/era-key.pem").expanduser())
EC2_DB    = "/home/ubuntu/era_docs.duckdb"

SEP  = "═" * 65
SEP2 = "─" * 65

COST_PER_PROMISE = 0.00718   # $4.74 / 660 promises (from 100-company test)


# ── 1. Batch process ──────────────────────────────────────────────────────────
def check_process():
    print(f"\n{SEP}")
    print("  1. BATCH PROCESS")
    print(SEP2)
    result = subprocess.run(
        ["ps", "aux"], capture_output=True, text=True
    )
    lines = [l for l in result.stdout.splitlines() if "batch_promise_score" in l and "grep" not in l]
    if lines:
        parts = lines[0].split()
        pid, cpu, mem = parts[1], parts[2], parts[3]
        print(f"  ✓ RUNNING   PID={pid}  CPU={cpu}%  MEM={mem}%")
    else:
        print("  ✗ NOT RUNNING — batch has finished or crashed")
    print()


# ── 2. Local DB ───────────────────────────────────────────────────────────────
def open_db():
    try:
        return duckdb.connect(str(DB_PATH), read_only=True), False
    except duckdb.IOException:
        real = DB_PATH.resolve()
        wal  = Path(str(real) + ".wal")
        shutil.copy2(str(real), str(SNAP))
        if wal.exists():
            shutil.copy2(str(wal), str(SNAP_WAL))
        return duckdb.connect(str(SNAP), read_only=True), True


def check_local_db():
    print(f"{SEP}")
    print("  2. LOCAL DB — SCORED COMPANIES")
    print(SEP2)

    conn, snapped = open_db()
    if snapped:
        print("  (DB locked — using WAL snapshot)\n")

    # Scored companies
    scored = conn.execute("""
        SELECT symbol, promise_year, delivery_year,
               COUNT(*)                                              AS prm,
               SUM(CASE WHEN status='MET'        THEN 1 ELSE 0 END) AS met,
               SUM(CASE WHEN status='MISSED'     THEN 1 ELSE 0 END) AS msd,
               SUM(CASE WHEN status='UNMEASURED' THEN 1 ELSE 0 END) AS unm
        FROM   promise_vs_delivery
        GROUP  BY symbol, promise_year, delivery_year
        ORDER  BY symbol
    """).fetchall()

    total_p = sum(r[3] for r in scored)
    total_c = total_p * COST_PER_PROMISE
    total_met = sum(r[4] for r in scored)
    total_msd = sum(r[5] for r in scored)
    total_unm = sum(r[6] for r in scored)

    print(f"  {'Symbol':<16} {'Yr':<9} {'Prm':>3} {'MET':>4} {'MSD':>4} {'UNM':>4}  {'Est Cost':>9}")
    print(f"  {'-'*60}")
    for sym, py, dy, prm, met, msd, unm in scored:
        c = prm * COST_PER_PROMISE
        print(f"  {sym:<16} {py}→{dy}  {prm:>3}  {met:>4}  {msd:>4}  {unm:>4}  ${c:>8.4f}")

    print()
    print(f"  Companies scored : {len(scored)}")
    print(f"  Total promises   : {total_p}  (MET={total_met}  MISSED={total_msd}  UNMEASURED={total_unm})")
    print(f"  Est. total cost  : ${total_c:.4f}")
    print()

    return conn, set(r[0] for r in scored), snapped


# ── 3. Not done — with reason ─────────────────────────────────────────────────
def check_not_done(conn, scored_syms):
    print(f"{SEP}")
    print("  3. COMPANIES NOT SCORED — WITH REASON")
    print(SEP2)

    # All symbols with >= 2 fiscal years (eligible for scoring)
    rows = conn.execute("""
        SELECT symbol, COUNT(DISTINCT TRY_CAST(fiscal_year AS INTEGER)) AS yrs
        FROM   doc_registry
        WHERE  TRY_CAST(fiscal_year AS INTEGER) IS NOT NULL
        GROUP  BY symbol
        ORDER  BY symbol
    """).fetchall()

    only_one_year  = [r[0] for r in rows if r[1] < 2]
    eligible       = [r[0] for r in rows if r[1] >= 2]
    not_scored     = [s for s in eligible if s not in scored_syms]

    # Not in doc_registry at all (zero docs ingested)
    # Compare against companies table
    try:
        all_companies = [r[0] for r in conn.execute(
            "SELECT DISTINCT symbol FROM doc_registry ORDER BY symbol"
        ).fetchall()]
    except Exception:
        all_companies = []

    print(f"  Eligible (≥2 fiscal years) : {len(eligible)}")
    print(f"  Already scored             : {len(scored_syms)}")
    print(f"  Remaining in queue         : {len(not_scored)}")
    print(f"  Skipped (only 1 year)      : {len(only_one_year)}")
    print()

    if not_scored:
        # Bucket into: still queued (if batch running) vs truly skipped
        print(f"  Not yet scored ({len(not_scored)} companies):")
        for i, s in enumerate(not_scored, 1):
            end = "\n" if i % 8 == 0 else "  "
            print(f"  {s:<12}", end=end)
        print()

    if only_one_year:
        print(f"\n  Only 1 fiscal year — cannot score ({len(only_one_year)} companies):")
        for i, s in enumerate(only_one_year, 1):
            end = "\n" if i % 8 == 0 else "  "
            print(f"  {s:<12}", end=end)
        print()

    print()


# ── 4. S3 ─────────────────────────────────────────────────────────────────────
def check_s3():
    print(f"{SEP}")
    print("  4. S3 STATUS")
    print(SEP2)
    try:
        result = subprocess.run(
            ["aws", "s3", "ls", f"s3://{S3_BUCKET}/{S3_KEY}"],
            capture_output=True, text=True, timeout=15
        )
        if result.returncode == 0 and result.stdout.strip():
            line = result.stdout.strip()
            # e.g. "2024-05-25 14:32:10  7456123456 era_docs.duckdb"
            parts = line.split()
            date, time_, size_bytes = parts[0], parts[1], int(parts[2])
            size_gb = size_bytes / 1e9
            print(f"  Last upload : {date} {time_} UTC")
            print(f"  File size   : {size_gb:.2f} GB")
        else:
            print(f"  Could not read S3: {result.stderr.strip()[:100]}")
    except FileNotFoundError:
        print("  aws CLI not found — install awscli to check S3")
    except Exception as e:
        print(f"  S3 check failed: {e}")
    print()


# ── 5. EC2 ────────────────────────────────────────────────────────────────────
def check_ec2():
    print(f"{SEP}")
    print("  5. EC2 STATUS")
    print(SEP2)

    ec2_script = (
        "python3 -c \""
        "import duckdb; conn = duckdb.connect('" + EC2_DB + "', read_only=True);"
        "rows = conn.execute(\\\"SELECT COUNT(DISTINCT symbol), COUNT(*) FROM promise_vs_delivery\\\").fetchone();"
        "print(f'Companies on EC2: {rows[0]}  Promises: {rows[1]}');"
        "conn.close()\""
    )

    try:
        result = subprocess.run(
            ["ssh", "-i", EC2_KEY, "-o", "ConnectTimeout=10",
             "-o", "StrictHostKeyChecking=no", EC2_HOST, ec2_script],
            capture_output=True, text=True, timeout=20
        )
        if result.returncode == 0:
            print(f"  {result.stdout.strip()}")
        else:
            print(f"  EC2 query failed: {result.stderr.strip()[:150]}")
    except subprocess.TimeoutExpired:
        print("  EC2 connection timed out")
    except Exception as e:
        print(f"  EC2 check failed: {e}")
    print()


# ── 6. SSD advice ─────────────────────────────────────────────────────────────
def check_ssd(batch_running: bool, not_done_count: int):
    print(f"{SEP}")
    print("  6. SSD — DO YOU NEED IT PLUGGED IN?")
    print(SEP2)
    if batch_running:
        print(f"  ✗ YES — batch is still running ({not_done_count} companies left).")
        print("    Keep SSD plugged in until the batch finishes.")
        print("    Safe to unplug after you see: 'Batch complete.' in the terminal.")
    else:
        print("  ✓ Batch has finished — safe to unplug the SSD.")
        print("    Make sure the final S3 upload completed (check section 4 above).")
        print("    Once S3 is up to date, EC2 will serve all scored companies.")
    print()
    print(f"{SEP}\n")


# ── main ─────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        sys.exit(1)

    check_process()

    # Check if batch is running
    ps = subprocess.run(["ps", "aux"], capture_output=True, text=True)
    batch_running = any(
        "batch_promise_score" in l and "grep" not in l
        for l in ps.stdout.splitlines()
    )

    conn, scored_syms, snapped = check_local_db()
    check_not_done(conn, scored_syms)
    conn.close()
    if snapped:
        SNAP.unlink(missing_ok=True)
        SNAP_WAL.unlink(missing_ok=True)

    check_s3()
    check_ec2()

    # Count remaining (recompute quickly)
    try:
        c2, _ = open_db()
        eligible = c2.execute("""
            SELECT COUNT(DISTINCT symbol) FROM doc_registry
            WHERE  TRY_CAST(fiscal_year AS INTEGER) IS NOT NULL
            GROUP  BY symbol HAVING COUNT(DISTINCT TRY_CAST(fiscal_year AS INTEGER)) >= 2
        """).fetchall()
        not_done_count = len(eligible) - len(scored_syms)
        c2.close()
        SNAP.unlink(missing_ok=True)
        SNAP_WAL.unlink(missing_ok=True)
    except Exception:
        not_done_count = 0

    check_ssd(batch_running, not_done_count)
