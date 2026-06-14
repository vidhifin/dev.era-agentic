#!/usr/bin/env python3
"""
Weekly financials freshness cron — NON-DESTRUCTIVE by design.

What it does (in order):
  0. Back up india_market.duckdb to a timestamped copy (rollback safety).
  1. Pick TARGETS = companies whose latest annual FY is BEHIND the current target FY
     (so a newly-reported year can be picked up), excluding dead/illiquid tickers
     (more than 2 FYs behind) AND excluding suspected non-March / Dec-FY companies
     (year-gap signature) until task #92 (fiscal-calendar fix) lands.
  2. Snapshot every existing annual cell for those targets.
  3. Screener re-scrape (build_financials, force) — SOURCE 1.
  4. RECONCILE: revert any pre-existing non-null cell that the scrape changed.
     => the cron can only ADD new years and FILL nulls; it never rewrites history.
  5. yfinance cash fill (build_cash_from_yfinance) over ALL latest-year null-cash
     rows — SOURCE 2 (fill-null-only, already non-destructive).
  6. Delete both-null phantom annual rows.
  7. Write a change-log CSV (new rows + filled cells + any reverted conflicts).

Requires era-api stopped (DuckDB needs exclusive write). Wire via cron with the
pm2 stop/restart pattern (see crontab line at bottom of this file's docstring).

  # Example crontab (Sunday 03:00 server time, low traffic):
  # 0 3 * * 0  cd /home/ubuntu/era-agentic && pm2 stop era-api && \
  #            /usr/bin/python3 cron_refresh_financials.py >> cron_refresh_financials.log 2>&1 ; \
  #            pm2 start era-api
"""
import os, sys, shutil, datetime, csv
import duckdb
import india_market as im

# Honor LOCAL_DB_PATH (the copy-swap scratch) so this cron writes the scratch, not
# the live file in place; falls back to the local default.
DB = os.environ.get("LOCAL_DB_PATH") or "india_market.duckdb"
PROTECT = [  # financial value columns we must never silently overwrite
    "revenue","net_profit","ebitda","eps","assets","liabilities","equity","debt",
    "operating_cash_flow","capital_expenditure","depreciation_amortisation",
    "shares_outstanding","cash_equivalents","profit_before_tax","tax_expense",
    "book_value_per_share","other_income","interest_expense","fixed_assets",
    "investments_bs","investing_cf","cash_from_financing","net_cash_flow",
    "free_cash_flow","dividend_payout_pct","operating_profit","ebit",
    "equity_capital","reserves","cwip",
]

def _material(o, n, tol=0.005):
    """True if an o->n change is material enough to log (>0.5% or sign flip).
    Note: reverts happen regardless — this only controls log noise."""
    try:
        o = float(o); n = float(n)
        if o == 0: return abs(n) > 1e-6
        if (o > 0) != (n > 0): return True
        return abs(n - o) / abs(o) > tol
    except (TypeError, ValueError):
        return o != n

def target_fy(today=None):
    d = today or datetime.date.today()
    # Indian FY ends 31 Mar; FY label = year of that March. Latest completed FY:
    return d.year if d.month >= 4 else d.year - 1

def _snapshot(con, symbols):
    snap = {}
    if not symbols:
        return snap
    cols = ["symbol","year"] + PROTECT
    q = f"SELECT {','.join(cols)} FROM financials WHERE period='annual' AND symbol IN ({','.join(['?']*len(symbols))})"
    for row in con.execute(q, symbols).fetchall():
        d = dict(zip(cols, row))
        snap[(d["symbol"], d["year"])] = {k: d[k] for k in PROTECT}
    return snap

def main():
    log = []
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    # 0. backup
    bdir = "db_backups"; os.makedirs(bdir, exist_ok=True)
    backup = f"{bdir}/india_market_{ts}.duckdb"
    shutil.copy2(DB, backup)
    print(f"[{ts}] backup -> {backup}", flush=True)

    tfy = target_fy()

    # 1. targets + suspect (non-March/Dec-FY) exclusion
    con = duckdb.connect(DB, read_only=True)
    latest = {s: y for s, y in con.execute(
        "SELECT symbol, MAX(year) FROM financials WHERE period='annual' GROUP BY symbol").fetchall()}
    # suspected non-March / FY-transition companies (internal year-gaps) -> exclude until #92
    suspects = set()
    for s in latest:
        ys = sorted(r[0] for r in con.execute(
            "SELECT DISTINCT year FROM financials WHERE symbol=? AND period='annual' AND year>=2016", [s]).fetchall())
        if len(ys) >= 2 and ys[-1] >= tfy-2 and set(ys) != set(range(ys[0], ys[-1]+1)):
            suspects.add(s)
    targets = [s for s, y in latest.items()
               if y < tfy and y >= tfy-2 and s not in suspects]   # behind, alive, not suspect
    cash_targets = [r[0] for r in con.execute(
        """SELECT symbol FROM financials f WHERE period='annual' AND cash_equivalents IS NULL
           AND year=(SELECT MAX(year) FROM financials f2 WHERE f2.symbol=f.symbol AND f2.period='annual')""").fetchall()]
    con.close()
    print(f"target FY={tfy} | screener targets={len(targets)} | suspects excluded={len(suspects)} | cash targets={len(cash_targets)}", flush=True)

    # 2. snapshot
    rcon = duckdb.connect(DB, read_only=True)
    old = _snapshot(rcon, targets)
    rcon.close()

    # 3. Screener re-scrape (SOURCE 1)
    im.init_db()
    if targets:
        im.build_financials(targets, force=True)

    # 4. phantom guard FIRST — drop both-null rows the scrape may have re-created,
    #    so transient empty FY rows don't get logged as NEW_YEAR churn.
    con = duckdb.connect(DB, read_only=False)
    con.execute("DELETE FROM financials WHERE period='annual' AND revenue IS NULL AND net_profit IS NULL")

    # 5. reconcile — protect historical data: revert ANY pre-existing non-null cell
    #    that changed (always), but only LOG material changes (>0.5%); skip rounding noise.
    reverts = 0; noise = 0; new_rows = 0; fills = 0
    if targets:
        cols = ["symbol","year"] + PROTECT
        q = f"SELECT {','.join(cols)} FROM financials WHERE period='annual' AND symbol IN ({','.join(['?']*len(targets))})"
        new = {}
        for row in con.execute(q, targets).fetchall():
            d = dict(zip(cols, row)); new[(d["symbol"], d["year"])] = {k: d[k] for k in PROTECT}
        for key, newvals in new.items():
            oldvals = old.get(key)
            if oldvals is None:
                new_rows += 1; log.append([key[0], key[1], "NEW_YEAR", "", ""]); continue
            for col in PROTECT:
                o, n = oldvals[col], newvals[col]
                if o is not None and n != o:
                    # historical value changed -> revert to protect past data (always)
                    con.execute(f"UPDATE financials SET {col}=? WHERE symbol=? AND year=? AND period='annual'", [o, key[0], key[1]])
                    if _material(o, n):
                        reverts += 1; log.append([key[0], key[1], f"REVERT:{col}", o, n])
                    else:
                        noise += 1   # rounding-level; reverted silently
                elif o is None and n is not None:
                    fills += 1; log.append([key[0], key[1], f"FILL:{col}", "", n])
    con.close()

    # 6. yfinance cash fill (SOURCE 2) — fill-null-only, non-destructive
    if cash_targets:
        im.build_cash_from_yfinance(cash_targets)

    # 7. change-log
    logpath = f"{bdir}/changelog_{ts}.csv"
    with open(logpath, "w", newline="") as f:
        w = csv.writer(f); w.writerow(["symbol","year","action","old","new"]); w.writerows(log)
    print(f"DONE: new_year_rows={new_rows} cells_filled={fills} material_reverts={reverts} rounding_reverts_silent={noise} | log={logpath}", flush=True)
    if reverts:
        print(f"  ⚠ {reverts} MATERIAL historical cells were about to be overwritten and were REVERTED — review {logpath}", flush=True)

if __name__ == "__main__":
    main()
