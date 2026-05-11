"""
build_synthetic_index_prices.py
--------------------------------
Computes synthetic historical price series for indices that yfinance cannot
provide: NIFTYMID100 and NIFTYSML100.

Method:
  - Use constituent weights from index_constituents (already in DB).
  - For each trading day D, find constituents with prices on BOTH D and D-1.
  - Re-normalize weights among available constituents.
  - Synthetic close[D] = close[D-1] × Σ(w_i × close_i[D] / close_i[D-1])
  - Base = 1000.0 on the START_DATE below (first trading day of 2015).

Result stored in index_prices; index_metadata.price_from / price_to updated.

Run:
    python3 /Users/mukulpandit/Desktop/ERA/era-agentic/build_synthetic_index_prices.py
    python3 /Users/mukulpandit/Desktop/ERA/era-agentic/build_synthetic_index_prices.py --motherduck
"""

import os, sys, argparse
from pathlib import Path
from datetime import date, datetime

START_DATE = "2015-01-01"   # base level = 1000 on first trading day on/after this date
BASE_VALUE  = 1000.0
SYNTHETIC_INDICES = ["NIFTYMID100", "NIFTYSML100"]


# ─────────────────────────────────────────────────────────────────────────────

def build_synthetic(con, label: str):
    today_str = date.today().isoformat()

    for idx_sym in SYNTHETIC_INDICES:
        # ── 1. Fetch constituent symbols + weights ────────────────────────────
        rows_w = con.execute(
            "SELECT symbol, weight_pct FROM index_constituents WHERE index_symbol=?", [idx_sym]
        ).fetchall()
        if not rows_w:
            print(f"  ⚠️  {idx_sym}: no constituents — skipped")
            continue

        weights = {r[0]: (r[1] or 0.0) for r in rows_w}
        syms    = list(weights.keys())
        ph      = ",".join([f"'{s}'" for s in syms])

        # ── 2. Check for existing data in index_prices ────────────────────────
        existing_latest = con.execute(
            "SELECT MAX(date) FROM index_prices WHERE index_symbol=?", [idx_sym]
        ).fetchone()[0]

        if existing_latest:
            # incremental: start from day after last stored date
            from datetime import timedelta
            fetch_from = (
                datetime.strptime(str(existing_latest), "%Y-%m-%d") + timedelta(days=1)
            ).strftime("%Y-%m-%d")
            if fetch_from >= today_str:
                n = con.execute(
                    "SELECT COUNT(*) FROM index_prices WHERE index_symbol=?", [idx_sym]
                ).fetchone()[0]
                print(f"  ✓  {idx_sym}: already up to date ({n:,} rows, latest {existing_latest})")
                continue
            # Need one day of look-back to compute first return
            from datetime import timedelta
            look_back = (
                datetime.strptime(fetch_from, "%Y-%m-%d") - timedelta(days=5)
            ).strftime("%Y-%m-%d")
            price_start = look_back
            prev_level  = con.execute(
                "SELECT close FROM index_prices WHERE index_symbol=? ORDER BY date DESC LIMIT 1",
                [idx_sym]
            ).fetchone()[0]
        else:
            fetch_from  = START_DATE
            price_start = START_DATE
            prev_level  = None  # will be set to BASE_VALUE on first day

        # ── 3. Fetch all daily prices for constituents (vectorised) ───────────
        print(f"\n  {idx_sym}: building synthetic prices {fetch_from} → {today_str}…")
        price_rows = con.execute(f"""
            SELECT symbol, date, close
            FROM prices
            WHERE symbol IN ({ph})
              AND date >= '{price_start}'
              AND date <= '{today_str}'
              AND close IS NOT NULL AND close > 0
            ORDER BY date, symbol
        """).fetchall()

        if not price_rows:
            print(f"    ⚠️  no constituent price data in range")
            continue

        # Build {date → {symbol → close}} map
        from collections import defaultdict
        by_date = defaultdict(dict)
        for sym, dt, close in price_rows:
            by_date[str(dt)][sym] = close

        all_dates  = sorted(by_date.keys())
        new_rows   = []   # (index_symbol, date, open, high, low, close)
        prev_prices = {}

        first_new_date = fetch_from

        for dt in all_dates:
            prices_today = by_date[dt]

            if prev_prices:
                # Constituents with prices on both days
                common = {s for s in prices_today if s in prev_prices}
                if common:
                    w_sum  = sum(weights.get(s, 0.0) for s in common)
                    if w_sum > 0:
                        ret = sum(
                            weights.get(s, 0.0) * prices_today[s] / prev_prices[s]
                            for s in common
                        ) / w_sum
                        level = round(prev_level * ret, 4)
                    else:
                        level = prev_level
                else:
                    level = prev_level

                # Only store rows that fall in the new range
                if dt >= first_new_date:
                    new_rows.append((idx_sym, dt, None, None, None, level))
                prev_level = level
            else:
                # Very first day — set base value
                prev_level = BASE_VALUE
                if dt >= first_new_date:
                    new_rows.append((idx_sym, dt, None, None, None, BASE_VALUE))

            prev_prices = prices_today

        if not new_rows:
            print(f"    ⚠️  no new rows to insert")
            continue

        # ── 4. Insert into index_prices ───────────────────────────────────────
        con.executemany("""
            INSERT OR REPLACE INTO index_prices
                (index_symbol, date, open, high, low, close)
            VALUES (?,?,?,?,?,?)
        """, new_rows)

        # ── 5. Update price_from / price_to in index_metadata ────────────────
        con.execute("""
            UPDATE index_metadata
            SET price_from = (SELECT MIN(date) FROM index_prices WHERE index_symbol=?),
                price_to   = (SELECT MAX(date) FROM index_prices WHERE index_symbol=?)
            WHERE index_symbol = ?
        """, [idx_sym, idx_sym, idx_sym])

        total = con.execute(
            "SELECT COUNT(*) FROM index_prices WHERE index_symbol=?", [idx_sym]
        ).fetchone()[0]
        meta  = con.execute(
            "SELECT price_from, price_to FROM index_metadata WHERE index_symbol=?", [idx_sym]
        ).fetchone()
        cov   = len({r[0] for _, _, c in [price_rows[0]] for r in [price_rows[0]] if False} or
                    {r[0] for r in price_rows}) / len(syms) * 100  # rough coverage pct

        print(f"    ✅  +{len(new_rows):,} rows → {total:,} total  "
              f"({meta[0]} → {meta[1]})")
        print(f"        base {BASE_VALUE:.0f} on {all_dates[0]}, "
              f"latest synthetic close = {new_rows[-1][5]:.1f}")

    print(f"\n  [{label}] Done.")


# ─────────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--motherduck", action="store_true",
                        help="Also apply to MotherDuck after local DB")
    args = parser.parse_args()

    import duckdb

    local_db = Path(__file__).parent.parent / "india_market.duckdb"
    if not local_db.exists():
        sys.exit(f"❌  Local DB not found: {local_db}")

    print(f"\n── Local DB ──────────────────────────────────────────────────────────")
    con = duckdb.connect(str(local_db))
    build_synthetic(con, "Local")
    con.close()

    if args.motherduck:
        env = Path(__file__).parent / "era-server" / ".env"
        if env.exists():
            with open(env) as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, _, v = line.partition("=")
                    k = k.strip(); v = v.strip().strip('"').strip("'")
                    if k and k not in os.environ:
                        os.environ[k] = v
        token = os.getenv("MOTHERDUCK_TOKEN", "").strip()
        db    = os.getenv("MOTHERDUCK_DB", "india_market").strip()
        if not token:
            sys.exit("❌  MOTHERDUCK_TOKEN not set")
        os.environ["motherduck_token"] = token
        print(f"\n── MotherDuck: md:{db} ────────────────────────────────────────────")
        con_md = duckdb.connect(f"md:{db}")
        build_synthetic(con_md, "MotherDuck")
        con_md.close()


if __name__ == "__main__":
    main()
