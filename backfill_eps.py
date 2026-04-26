#!/usr/bin/env python3
"""
backfill_eps.py
===============
Fills gaps in india_market.duckdb annual financial records using two strategies:

  PHASE 0  (no internet — pure DB computation)
    Computes annual EPS / revenue / net_profit from existing quarterly records.
    Mapping: annual year=N  ←  sum of quarterly year=(N-1), quarters 1-4.
    Only patches rows where the annual field is NULL and all 4 quarterly rows exist.
    Fixes companies like TCS where annual P&L scrape failed but quarterly data is present.

  PHASE 1  (requires internet — yfinance)
    Uses yfinance income_stmt (last ~4 annual periods) and quarterly_income_stmt
    to backfill revenue / PAT / EPS for years missing these columns.
    NOTE: yfinance earnings_dates does NOT work for Indian NSE stocks.

Run locally on your Mac (not in Cowork sandbox):
    python3 backfill_eps.py                             # all companies, phase 0+1
    python3 backfill_eps.py HDFCBANK TCS RELIANCE INFY  # specific symbols
    python3 backfill_eps.py --phase0-only               # no internet, DB compute only
    python3 backfill_eps.py --limit 200 --delay 0.3
    python3 backfill_eps.py --db /path/to/india_market.duckdb

Stop stock_server.py first (it holds the DB write-lock).
Restart it after the script finishes.
"""

import sys, math, time, argparse, warnings
from pathlib import Path
from collections import defaultdict

warnings.filterwarnings("ignore")

# ── Bootstrap ─────────────────────────────────────────────────────────────────
def _pip(*pkgs):
    import subprocess
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "--break-system-packages", "-q", *pkgs]
    )

try:
    import duckdb
except ImportError:
    _pip("duckdb"); import duckdb

# ── DB path ───────────────────────────────────────────────────────────────────
_THIS_DIR = Path(__file__).parent
_ERA_DIR  = _THIS_DIR.parent

DB_SEARCH = [
    _THIS_DIR / "india_market.duckdb",
    _ERA_DIR  / "india_market.duckdb",
    Path.home() / "Desktop" / "ERA" / "india_market.duckdb",
]

def find_db() -> Path:
    for p in DB_SEARCH:
        if p.exists():
            return p
    raise FileNotFoundError(
        "india_market.duckdb not found. Use --db /path/to/india_market.duckdb"
    )

# ── Helpers ───────────────────────────────────────────────────────────────────
def _sf(v, nd: int = 2):
    try:
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, nd)
    except Exception:
        return None


# ══════════════════════════════════════════════════════════════════════════════
#  PHASE 0 — compute annual from quarterly (no internet needed)
# ══════════════════════════════════════════════════════════════════════════════
def phase0_compute_from_quarterly(con, symbols: list[str]) -> int:
    """
    For each symbol, for each quarterly year Y where all 4 quarters have data,
    patch the annual year=(Y+1) row if its fields are NULL.

    Mapping verified empirically:
      RELIANCE  annual FY2024=51.45  == quarterly year=2023 sum=51.45  ✓
      INFY      annual FY2024=63.2   == quarterly year=2023 sum=63.2   ✓
      TCS       annual FY2026=136.01 == quarterly year=2025 sum=136.01 ✓
    """
    print("\n─── Phase 0: compute annual from quarterly (DB-only) ───")
    total_patched = 0

    for sym in symbols:
        # Load existing annual state
        ann = {
            r[0]: {"eps": r[1], "revenue": r[2], "net_profit": r[3]}
            for r in con.execute(
                "SELECT year, eps, revenue, net_profit "
                "FROM financials WHERE symbol=? AND period='annual' AND quarter=0",
                [sym]
            ).fetchall()
        }

        # Load all quarterly records that have at least one non-null value
        qtrs_raw = con.execute(
            "SELECT year, quarter, eps, revenue, net_profit "
            "FROM financials "
            "WHERE symbol=? AND period='quarterly' AND quarter BETWEEN 1 AND 4 "
            "ORDER BY year, quarter",
            [sym]
        ).fetchall()

        if not qtrs_raw:
            continue

        # Group by quarterly year
        by_qyr: dict[int, dict] = defaultdict(lambda: {"eps": [], "rev": [], "pat": []})
        for y, q, eps, rev, pat in qtrs_raw:
            by_qyr[y]["eps"].append(_sf(eps))
            by_qyr[y]["rev"].append(_sf(rev))
            by_qyr[y]["pat"].append(_sf(pat))

        sym_patched = 0
        for qyr, data in sorted(by_qyr.items()):
            ann_yr = qyr + 1   # annual year = quarterly year + 1

            # Only process if we have all 4 quarters
            if len(data["eps"]) < 4:
                continue

            # Sum each column (None values treated as 0 for sum; skip if all None)
            def _sum4(vals):
                non_null = [v for v in vals if v is not None]
                if not non_null:
                    return None
                if len(non_null) < 4:
                    return None  # partial data — don't sum
                return _sf(sum(non_null))

            eps_sum = _sum4(data["eps"])
            rev_sum = _sum4(data["rev"])
            pat_sum = _sum4(data["pat"])

            existing = ann.get(ann_yr)
            if existing is None:
                # Annual row doesn't exist at all — insert it
                if eps_sum is None and rev_sum is None and pat_sum is None:
                    continue
                try:
                    con.execute(
                        "INSERT INTO financials "
                        "(symbol, period, year, quarter, eps, revenue, net_profit) "
                        "VALUES (?, 'annual', ?, 0, ?, ?, ?) ON CONFLICT DO NOTHING",
                        [sym, ann_yr, eps_sum, rev_sum, pat_sum]
                    )
                    ann[ann_yr] = {"eps": eps_sum, "revenue": rev_sum, "net_profit": pat_sum}
                    sym_patched += 1
                except Exception as e:
                    print(f"  [{sym}] insert FY{ann_yr}: {e}")
            else:
                # Annual row exists — only patch NULL columns
                upd_eps = eps_sum if (eps_sum is not None and existing["eps"] is None) else None
                upd_rev = rev_sum if (rev_sum is not None and existing["revenue"] is None) else None
                upd_pat = pat_sum if (pat_sum is not None and existing["net_profit"] is None) else None
                if upd_eps is not None or upd_rev is not None or upd_pat is not None:
                    con.execute(
                        "UPDATE financials SET "
                        "  eps        = COALESCE(?, eps), "
                        "  revenue    = COALESCE(?, revenue), "
                        "  net_profit = COALESCE(?, net_profit) "
                        "WHERE symbol=? AND period='annual' AND year=? AND quarter=0",
                        [upd_eps, upd_rev, upd_pat, sym, ann_yr]
                    )
                    sym_patched += 1

        if sym_patched:
            print(f"  {sym}: patched {sym_patched} annual rows from quarterly")
        total_patched += sym_patched

    con.commit()
    print(f"  Phase 0 done — {total_patched} annual rows patched.\n")
    return total_patched


# ══════════════════════════════════════════════════════════════════════════════
#  PHASE 1 — yfinance income_stmt + quarterly_income_stmt
# ══════════════════════════════════════════════════════════════════════════════
def _load_yfinance():
    try:
        import yfinance as yf
        return yf
    except ImportError:
        _pip("yfinance")
        import yfinance as yf
        return yf


def phase1_yfinance_symbol(con, yf, sym: str, verbose: bool = False) -> tuple[int, str]:
    """
    Uses yfinance income_stmt (4 annual) and quarterly_income_stmt (~12 quarters)
    to patch recent years. Returns (patched_count, error_str).
    """
    existing = {
        r[0]: {"eps": r[1], "revenue": r[2], "net_profit": r[3]}
        for r in con.execute(
            "SELECT year, eps, revenue, net_profit "
            "FROM financials WHERE symbol=? AND period='annual' AND quarter=0",
            [sym]
        ).fetchall()
    }

    ns_sym = f"{sym}.NS"
    try:
        ticker = yf.Ticker(ns_sym)
    except Exception as e:
        return 0, f"Ticker: {e}"

    patched = 0
    errs: list[str] = []

    # ── helper: get a row value from a DataFrame ──────────────────────────────
    def gv(df, col_dt, *row_names):
        for nm in row_names:
            try:
                v = df.loc[nm, col_dt]
                r = _sf(v)
                if r is not None:
                    return r
            except Exception:
                pass
        return None

    # ── helper: patch one annual year ─────────────────────────────────────────
    def patch_year(fy, eps_v, rev_cr, pat_cr):
        nonlocal patched
        ex = existing.get(fy)
        if ex is None:
            if not any([eps_v, rev_cr, pat_cr]):
                return
            try:
                con.execute(
                    "INSERT INTO financials "
                    "(symbol, period, year, quarter, eps, revenue, net_profit) "
                    "VALUES (?, 'annual', ?, 0, ?, ?, ?) ON CONFLICT DO NOTHING",
                    [sym, fy, eps_v, rev_cr, pat_cr]
                )
                existing[fy] = {"eps": eps_v, "revenue": rev_cr, "net_profit": pat_cr}
                patched += 1
            except Exception as e:
                errs.append(f"ins FY{fy}: {e}")
        else:
            upd_eps = eps_v if (eps_v is not None and ex["eps"] is None) else None
            upd_rev = rev_cr if (rev_cr is not None and ex["revenue"] is None) else None
            upd_pat = pat_cr if (pat_cr is not None and ex["net_profit"] is None) else None
            if any([upd_eps, upd_rev, upd_pat]):
                try:
                    con.execute(
                        "UPDATE financials SET "
                        "  eps        = COALESCE(?, eps), "
                        "  revenue    = COALESCE(?, revenue), "
                        "  net_profit = COALESCE(?, net_profit) "
                        "WHERE symbol=? AND period='annual' AND year=? AND quarter=0",
                        [upd_eps, upd_rev, upd_pat, sym, fy]
                    )
                    patched += 1
                except Exception as e:
                    errs.append(f"upd FY{fy}: {e}")

    # ── income_stmt: last ~4 annual periods ───────────────────────────────────
    try:
        stmt = ticker.income_stmt
        if stmt is not None and not stmt.empty:
            if verbose:
                print(f"  [{sym}] income_stmt rows: {list(stmt.index[:6])}")
            for col_dt in stmt.columns:
                fy = col_dt.year if col_dt.month <= 3 else col_dt.year + 1
                eps_v   = gv(stmt, col_dt, "Basic EPS", "Diluted EPS")
                rev_abs = gv(stmt, col_dt, "Total Revenue", "Operating Revenue")
                pat_abs = gv(stmt, col_dt, "Net Income",
                             "Net Income Common Stockholders",
                             "Net Income From Continuing Operations")
                rev_cr = _sf(rev_abs / 1e7) if rev_abs else None
                pat_cr = _sf(pat_abs / 1e7) if pat_abs else None
                if verbose and any([eps_v, rev_cr, pat_cr]):
                    print(f"    FY{fy}: eps={eps_v} rev={rev_cr} pat={pat_cr}")
                patch_year(fy, eps_v, rev_cr, pat_cr)
    except Exception as e:
        errs.append(f"income_stmt: {e}")

    # ── quarterly_income_stmt: compute annual by summing 4 quarters ───────────
    try:
        qstmt = ticker.quarterly_income_stmt
        if qstmt is not None and not qstmt.empty:
            if verbose:
                print(f"  [{sym}] qtrly_income_stmt cols: {list(qstmt.columns)[:6]}")

            # Group by FY year (annual FY = quarterly_year + 1)
            fy_buckets: dict[int, dict] = defaultdict(lambda: {"eps": [], "rev": [], "pat": [], "n": 0})
            for col_dt in qstmt.columns:
                # Determine FY: quarterly year is when the period STARTS
                # yfinance quarterly columns are period-end dates
                q_end_yr = col_dt.year if col_dt.month > 3 else col_dt.year - 1
                fy = q_end_yr + 1  # same formula: annual FY(N) = quarterly year(N-1)

                eps_v   = gv(qstmt, col_dt, "Basic EPS", "Diluted EPS")
                rev_abs = gv(qstmt, col_dt, "Total Revenue", "Operating Revenue")
                pat_abs = gv(qstmt, col_dt, "Net Income",
                             "Net Income Common Stockholders")
                fy_buckets[fy]["eps"].append(eps_v)
                fy_buckets[fy]["rev"].append(rev_abs)
                fy_buckets[fy]["pat"].append(pat_abs)
                fy_buckets[fy]["n"] += 1

            for fy, bkt in fy_buckets.items():
                if bkt["n"] < 4:
                    continue  # skip incomplete FY
                def _sum_nonnull(lst):
                    nn = [v for v in lst if v is not None]
                    return _sf(sum(nn)) if len(nn) == 4 else None

                eps_v  = _sum_nonnull(bkt["eps"])
                rev_cr = _sf(_sum_nonnull(bkt["rev"]) / 1e7) if _sum_nonnull(bkt["rev"]) else None
                pat_cr = _sf(_sum_nonnull(bkt["pat"]) / 1e7) if _sum_nonnull(bkt["pat"]) else None
                patch_year(fy, eps_v, rev_cr, pat_cr)
    except Exception as e:
        errs.append(f"qtr_income_stmt: {e}")

    return patched, "; ".join(errs[:3]) if errs else ""


# ══════════════════════════════════════════════════════════════════════════════
#  Main
# ══════════════════════════════════════════════════════════════════════════════
def main():
    parser = argparse.ArgumentParser(
        description="Backfill historical EPS/Revenue/PAT in india_market.duckdb."
    )
    parser.add_argument("symbols", nargs="*",
                        help="Symbols to process (default: all in DB)")
    parser.add_argument("--limit",        type=int,   default=0)
    parser.add_argument("--delay",        type=float, default=0.5,
                        help="Seconds between yfinance calls (phase 1)")
    parser.add_argument("--db",           type=str,   default="",
                        help="Path to india_market.duckdb")
    parser.add_argument("--phase0-only",  action="store_true",
                        help="Only run phase 0 (no internet / yfinance)")
    parser.add_argument("--phase1-only",  action="store_true",
                        help="Only run phase 1 (yfinance)")
    parser.add_argument("--verbose",      action="store_true")
    args = parser.parse_args()

    db_path = Path(args.db) if args.db else find_db()
    print(f"DB: {db_path}")

    try:
        con = duckdb.connect(str(db_path))
    except Exception as e:
        if "lock" in str(e).lower() or "conflicting" in str(e).lower():
            print(
                "\n❌  DB is locked (likely stock_server.py is running).\n"
                "   Stop it with Ctrl+C in its terminal, then re-run this script.\n"
                "   Find PID:  lsof | grep india_market.duckdb\n"
            )
        else:
            print(f"\n❌  {e}\n")
        sys.exit(1)

    # ── Symbol list ───────────────────────────────────────────────────────────
    if args.symbols:
        symbols = [s.upper() for s in args.symbols]
    else:
        q = "SELECT DISTINCT symbol FROM companies ORDER BY symbol"
        if args.limit:
            q += f" LIMIT {args.limit}"
        symbols = [r[0] for r in con.execute(q).fetchall()]

    print(f"Symbols: {len(symbols)}")

    total = 0

    # ── Phase 0 ───────────────────────────────────────────────────────────────
    if not args.phase1_only:
        total += phase0_compute_from_quarterly(con, symbols)

    # ── Phase 1 ───────────────────────────────────────────────────────────────
    if not args.phase0_only:
        print("─── Phase 1: yfinance income_stmt + quarterly_income_stmt ───")
        try:
            yf = _load_yfinance()
        except Exception as e:
            print(f"  ⚠ yfinance not available: {e}. Skipping phase 1.")
            yf = None

        if yf:
            p1_total = 0
            for i, sym in enumerate(symbols, 1):
                n, err = phase1_yfinance_symbol(con, yf, sym, verbose=args.verbose)
                p1_total += n
                if n > 0:
                    tag = f"\033[32m+{n}\033[0m"
                elif err:
                    tag = "\033[31merr\033[0m"
                else:
                    tag = "  0"
                err_msg = f"  ← {err[:70]}" if err else ""
                print(f"  [{i:4d}/{len(symbols)}] {sym:<14} {tag}{err_msg}")

                if i % 100 == 0:
                    con.commit()

                time.sleep(args.delay)

            con.commit()
            total += p1_total
            print(f"  Phase 1 done — {p1_total} rows patched.\n")

    con.close()
    print(f"✅  Total rows inserted/patched: {total}")
    print("\nNext steps:")
    print("  1. Restart stock_server.py  →  price chart EPS bars will show more history")
    print("  2. Restart era-server       →  Financials tab will use updated local_db_fetcher")


if __name__ == "__main__":
    main()
