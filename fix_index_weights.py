"""
fix_index_weights.py
---------------------
Recomputes and backfills NULL weight_pct for the 9 index constituents
that were excluded by the old positive-EPS-only weight formula.

Affected indices: NIFTYENERGY, NIFTYMID100, NIFTYSML100

Strategy (same 3-tier logic now in build_indices.py):
  Tier 1: (close / eps) * net_profit  — positive-EPS companies
  Tier 2: shares_outstanding × price  — loss-making companies
  Tier 3: price alone                 — no financials (ABB, ENRIN)

After computing new market-cap proxies, ALL constituents in each index
are renormalized so weights sum to exactly 100.

Run:
    python3 /Users/mukulpandit/Desktop/ERA/era-agentic/fix_index_weights.py             # local DB
    python3 /Users/mukulpandit/Desktop/ERA/era-agentic/fix_index_weights.py --motherduck # both
"""
import os, sys, argparse
from pathlib import Path


def fix_db(db_conn, label: str):
    con = db_conn
    AFFECTED = ["NIFTYENERGY", "NIFTYMID100", "NIFTYSML100"]

    for idx in AFFECTED:
        syms = [r[0] for r in con.execute(
            "SELECT symbol FROM index_constituents WHERE index_symbol=? ORDER BY symbol", [idx]
        ).fetchall()]
        ph = ",".join([f"'{s}'" for s in syms])

        # Tier 1: positive EPS → (close/eps)*net_profit
        t1 = con.execute(f"""
            WITH lf AS (
                SELECT f.symbol,
                       arg_max(f.net_profit, f.year) AS net_profit,
                       arg_max(f.eps,        f.year) AS eps
                FROM financials f
                WHERE f.symbol IN ({ph})
                  AND f.period='annual' AND f.quarter=0
                  AND f.eps IS NOT NULL AND f.eps > 0
                  AND f.net_profit IS NOT NULL AND f.net_profit > 0
                GROUP BY f.symbol
            ),
            lp AS (
                SELECT symbol, arg_max(close, date) AS close
                FROM prices WHERE symbol IN ({ph}) GROUP BY symbol
            )
            SELECT lf.symbol, (lp.close / lf.eps) * lf.net_profit
            FROM lf JOIN lp ON lp.symbol = lf.symbol WHERE lp.close > 0
        """).fetchall()
        covered = {r[0] for r in t1}

        # Tier 2: loss-making → shares_outstanding × price
        rem2 = [s for s in syms if s not in covered]
        t2 = []
        if rem2:
            ph2 = ",".join([f"'{s}'" for s in rem2])
            t2 = con.execute(f"""
                WITH ls AS (
                    SELECT f.symbol, arg_max(f.shares_outstanding, f.year) AS shares
                    FROM financials f
                    WHERE f.symbol IN ({ph2})
                      AND f.period='annual' AND f.quarter=0
                      AND f.shares_outstanding IS NOT NULL AND f.shares_outstanding > 0
                    GROUP BY f.symbol
                ),
                lp AS (
                    SELECT symbol, arg_max(close, date) AS close
                    FROM prices WHERE symbol IN ({ph2}) GROUP BY symbol
                )
                SELECT ls.symbol, (ls.shares * lp.close) / 1e7  -- ₹ Cr units to match Tier-1
                FROM ls JOIN lp ON lp.symbol = ls.symbol WHERE lp.close > 0
            """).fetchall()
            covered |= {r[0] for r in t2}

        # Tier 3: price only (no financials at all)
        rem3 = [s for s in syms if s not in covered]
        t3 = []
        if rem3:
            ph3 = ",".join([f"'{s}'" for s in rem3])
            t3 = con.execute(f"""
                SELECT symbol, arg_max(close, date)
                FROM prices WHERE symbol IN ({ph3}) GROUP BY symbol
            """).fetchall()

        all_rows = t1 + t2 + t3
        proxy    = {r[0]: r[1] for r in all_rows if r[1] and r[1] > 0}
        total    = sum(proxy.values())

        if not total:
            print(f"  ⚠️  {idx}: no proxy data — skipped")
            continue

        # Normalise to 100%
        weights = {sym: round(v / total * 100, 4) for sym, v in proxy.items()}

        # Identify which tier each symbol used (for reporting)
        t1_set = {r[0] for r in t1}
        t2_set = {r[0] for r in t2}
        t3_set = {r[0] for r in t3}

        null_syms = [r[0] for r in con.execute(
            "SELECT symbol FROM index_constituents WHERE index_symbol=? AND weight_pct IS NULL", [idx]
        ).fetchall()]

        print(f"\n  {idx}: recomputing {len(syms)} constituents "
              f"({len(null_syms)} previously null)")

        for sym in null_syms:
            tier = "T1-EPS" if sym in t1_set else ("T2-Shares" if sym in t2_set else "T3-Price")
            wt   = weights.get(sym)
            print(f"    {sym:15s}  {tier}  →  weight={wt}")

        # Write all weights for this index (full renormalisation)
        for sym, wt in weights.items():
            con.execute(
                "UPDATE index_constituents SET weight_pct=? WHERE index_symbol=? AND symbol=?",
                [wt, idx, sym]
            )

        # Verify sum
        total_check = con.execute(
            "SELECT ROUND(SUM(weight_pct),4) FROM index_constituents WHERE index_symbol=?", [idx]
        ).fetchone()[0]
        null_remaining = con.execute(
            "SELECT COUNT(*) FROM index_constituents WHERE index_symbol=? AND weight_pct IS NULL", [idx]
        ).fetchone()[0]
        print(f"    ✅  weight sum={total_check}  null_remaining={null_remaining}")

    print(f"\n  [{label}] Done.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--motherduck", action="store_true")
    args = parser.parse_args()

    import duckdb

    local_db = Path(__file__).parent.parent / "india_market.duckdb"
    if not local_db.exists():
        sys.exit(f"❌  Local DB not found: {local_db}")

    print(f"\n── Local DB ─────────────────────────────────────────────────────")
    fix_db(duckdb.connect(str(local_db)), "Local")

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
        print(f"\n── MotherDuck: md:{db} ──────────────────────────────────────────")
        fix_db(duckdb.connect(f"md:{db}"), "MotherDuck")


if __name__ == "__main__":
    main()
