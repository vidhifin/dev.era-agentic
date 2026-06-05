"""
Compare watchlist CTE query vs LocalDBFetcher (valuation engine) for 5 symbols.
Runs actual DuckDB queries and prints side-by-side numbers.
"""

import sys
import math

DB_PATH = r"c:\Users\Keerti A M\Documents\era-agentic\era-agentic\india_market.duckdb"
SYMBOLS = ["INFY", "TCS", "HDFCBANK", "RELIANCE", "TATAMOTORS"]

try:
    import duckdb
except ImportError:
    print("ERROR: duckdb not installed. Run: pip install duckdb")
    sys.exit(1)

con = duckdb.connect(DB_PATH, read_only=True)

# ─────────────────────────────────────────────────────────────────────────────
# PART A — Watchlist CTE query (exact copy from watchlist_route._batch_quotes)
# ─────────────────────────────────────────────────────────────────────────────
print("=" * 80)
print("PART A: Watchlist CTE Query (watchlist_route._batch_quotes)")
print("=" * 80)

ph = ",".join(["?" for _ in SYMBOLS])
watchlist_sql = f"""
    WITH prices_latest AS (
        SELECT p.symbol, p.close AS cmp
        FROM   prices p
        JOIN   (SELECT symbol, MAX(date) AS md
                FROM   prices WHERE symbol IN ({ph}) GROUP BY symbol) lp
               ON p.symbol = lp.symbol AND p.date = lp.md
    ),
    fin_annual AS (
        SELECT f.symbol, f.eps, f.equity, f.debt,
               f.shares_outstanding, f.net_profit,
               f.depreciation_amortisation
        FROM   financials f
        JOIN   (SELECT symbol, MAX(year) AS my
                FROM   financials
                WHERE  symbol IN ({ph}) AND period = 'annual'
                       AND eps IS NOT NULL
                GROUP  BY symbol) la
               ON f.symbol = la.symbol AND f.year = la.my
        WHERE  f.period = 'annual' AND f.eps IS NOT NULL
    ),
    fin_qtr_ranked AS (
        SELECT symbol, net_profit, revenue,
               ROW_NUMBER() OVER (
                   PARTITION BY symbol
                   ORDER BY year DESC, quarter DESC
               ) AS rn
        FROM   financials
        WHERE  symbol IN ({ph}) AND quarter > 0
    ),
    div_data AS (
        SELECT symbol, SUM(value) AS div_sum
        FROM   corporate_actions
        WHERE  symbol IN ({ph})
          AND  action_type = 'dividend'
          AND  YEAR(date) >= YEAR(current_date) - 1
        GROUP  BY symbol
    )
    SELECT
        co.symbol,
        COALESCE(co.company_name, co.symbol)                              AS name,
        p.cmp,
        ROUND(p.cmp / NULLIF(fa.eps, 0), 2)                               AS pe,
        ROUND(fa.shares_outstanding * p.cmp / 1e7, 2)                     AS market_cap_cr,
        ROUND(d.div_sum / NULLIF(p.cmp, 0) * 100, 2)                      AS div_yld,
        ROUND(ql.net_profit, 2)                                            AS np_qtr,
        ROUND((ql.net_profit - qp.net_profit)
              / NULLIF(ABS(qp.net_profit), 0) * 100, 2)                   AS qtr_profit_var,
        ROUND(ql.revenue, 2)                                               AS sales_qtr,
        ROUND((ql.revenue - qp.revenue)
              / NULLIF(qp.revenue, 0) * 100, 2)                           AS qtr_sales_var,
        ROUND((fa.net_profit + COALESCE(fa.depreciation_amortisation, 0))
              / NULLIF(fa.equity + fa.debt, 0) * 100, 2)                  AS roce
    FROM   companies co
    LEFT JOIN prices_latest                          p  ON co.symbol = p.symbol
    LEFT JOIN fin_annual                             fa ON co.symbol = fa.symbol
    LEFT JOIN (SELECT * FROM fin_qtr_ranked WHERE rn = 1) ql ON co.symbol = ql.symbol
    LEFT JOIN (SELECT * FROM fin_qtr_ranked WHERE rn = 2) qp ON co.symbol = qp.symbol
    LEFT JOIN div_data                               d  ON co.symbol = d.symbol
    WHERE  co.symbol IN ({ph})
"""

wl_rows = con.execute(watchlist_sql, SYMBOLS * 5).fetchall()
cols_wl = ["symbol","name","cmp","pe","market_cap_cr","div_yld",
           "np_qtr","qtr_profit_var","sales_qtr","qtr_sales_var","roce"]

wl_data = {}
for row in wl_rows:
    d = dict(zip(cols_wl, row))
    wl_data[d["symbol"]] = d
    print(f"\n  {d['symbol']} ({d['name']})")
    for k in cols_wl[2:]:
        print(f"    {k:20s}: {d[k]}")

# ─────────────────────────────────────────────────────────────────────────────
# PART B — LocalDBFetcher approach (individual per-symbol queries)
# ─────────────────────────────────────────────────────────────────────────────
print("\n" + "=" * 80)
print("PART B: LocalDBFetcher Queries (per-symbol, valuation engine)")
print("=" * 80)

def sf(v, nd=2):
    try:
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, nd)
    except Exception:
        return None

ldb_data = {}
for sym in SYMBOLS:
    print(f"\n  {sym}")

    # Latest price
    price_row = con.execute(
        "SELECT close FROM prices WHERE symbol = ? ORDER BY date DESC LIMIT 1",
        [sym]
    ).fetchone()
    price = sf(price_row[0]) if price_row else None
    print(f"    {'price (close DESC LIMIT 1)':30s}: {price}")

    # Latest annual financials with non-null EPS
    fin_row = con.execute("""
        SELECT year, eps, equity, debt, shares_outstanding, net_profit, depreciation_amortisation
        FROM financials
        WHERE symbol = ? AND period = 'annual' AND eps IS NOT NULL
        ORDER BY year DESC LIMIT 1
    """, [sym]).fetchone()

    if fin_row:
        yr, eps, equity, debt, shares, np_, da = fin_row
        print(f"    {'fin_year':30s}: {yr}")
        print(f"    {'eps':30s}: {sf(eps)}")
        print(f"    {'equity':30s}: {sf(equity)}")
        print(f"    {'debt':30s}: {sf(debt)}")
        print(f"    {'shares_outstanding':30s}: {shares}")
        print(f"    {'net_profit':30s}: {sf(np_)}")
        print(f"    {'depreciation_amortisation':30s}: {sf(da)}")

        # Computed metrics
        pe = sf(price / eps) if (price and eps and eps != 0) else None
        mc = sf(shares * price / 1e7) if (shares and price) else None
        roce_num = (np_ or 0) + (da or 0)
        roce_den = (equity or 0) + (debt or 0)
        roce = sf(roce_num / roce_den * 100) if roce_den and roce_den != 0 else None
        print(f"    {'pe (price/eps)':30s}: {pe}")
        print(f"    {'market_cap_cr (shares*price/1e7)':30s}: {mc}")
        print(f"    {'roce ((np+da)/(eq+debt)*100)':30s}: {roce}")

        ldb_data[sym] = {
            "price": price, "year": yr, "eps": sf(eps),
            "equity": sf(equity), "debt": sf(debt),
            "shares": shares, "np": sf(np_), "da": sf(da),
            "pe": pe, "market_cap_cr": mc, "roce": roce
        }
    else:
        print(f"    NO annual financials with non-null EPS found")
        ldb_data[sym] = {"price": price}

    # Dividend yield from corporate_actions
    div_row = con.execute("""
        SELECT SUM(value)
        FROM corporate_actions
        WHERE symbol = ? AND action_type = 'dividend'
          AND YEAR(date) >= YEAR(current_date) - 1
    """, [sym]).fetchone()
    div_sum = div_row[0] if div_row else None
    div_yld = sf(div_sum / price * 100) if (div_sum and price and price > 0) else None
    print(f"    {'div_yld (sum/price*100)':30s}: {div_yld}  (div_sum={div_sum})")
    ldb_data[sym]["div_yld"] = div_yld

# ─────────────────────────────────────────────────────────────────────────────
# PART C — Side-by-side comparison
# ─────────────────────────────────────────────────────────────────────────────
print("\n" + "=" * 80)
print("PART C: Side-by-Side Comparison")
print("=" * 80)

COMPARE_FIELDS = [
    ("cmp/price",       "cmp",          "price"),
    ("pe",              "pe",           "pe"),
    ("market_cap_cr",   "market_cap_cr","market_cap_cr"),
    ("div_yld",         "div_yld",      "div_yld"),
    ("roce",            "roce",         "roce"),
]

header = f"{'Symbol':12s} {'Metric':18s} {'Watchlist':>14s} {'LocalDBFetcher':>14s} {'Match?':>8s}"
print(header)
print("-" * len(header))

all_match = True
for sym in SYMBOLS:
    wl  = wl_data.get(sym, {})
    ldb = ldb_data.get(sym, {})
    for label, wl_key, ldb_key in COMPARE_FIELDS:
        wv = wl.get(wl_key)
        lv = ldb.get(ldb_key)
        # Match if both None, or both floats within 0.01
        if wv is None and lv is None:
            match = "YES (both None)"
        elif wv is None or lv is None:
            match = "DIFF (one None)"
            all_match = False
        elif abs(float(wv) - float(lv)) < 0.015:
            match = "YES"
        else:
            match = f"DIFF ({abs(float(wv)-float(lv)):.2f})"
            all_match = False
        print(f"{sym:12s} {label:18s} {str(wv):>14s} {str(lv):>14s} {match:>8s}")
    print()

print("=" * 80)
if all_match:
    print("CONCLUSION: All compared metrics MATCH between watchlist CTE and LocalDBFetcher.")
else:
    print("CONCLUSION: Some metrics DIFFER. See rows marked DIFF above.")
print("=" * 80)

# ─────────────────────────────────────────────────────────────────────────────
# PART D — Extra diagnostics: check what year each engine picks for financials
# ─────────────────────────────────────────────────────────────────────────────
print("\nPART D: Annual financials year selected by each approach")
print("(Both use: period='annual', eps IS NOT NULL, MAX(year))")
for sym in SYMBOLS:
    wl_yr_row = con.execute("""
        SELECT MAX(year) FROM financials
        WHERE symbol = ? AND period = 'annual' AND eps IS NOT NULL
    """, [sym]).fetchone()
    wl_yr = wl_yr_row[0] if wl_yr_row else None
    ldb_yr = ldb_data.get(sym, {}).get("year")
    print(f"  {sym}: watchlist_CTE_max_year={wl_yr}  localdb_year={ldb_yr}  same={wl_yr == ldb_yr}")

# ─────────────────────────────────────────────────────────────────────────────
# PART E — Check price source differences
# ─────────────────────────────────────────────────────────────────────────────
print("\nPART E: Price source differences")
print("Watchlist: JOIN on MAX(date) per symbol (same WHERE clause)")
print("LocalDB:   ORDER BY date DESC LIMIT 1")
for sym in SYMBOLS:
    # Watchlist approach
    wl_price_row = con.execute("""
        SELECT p.close, p.date FROM prices p
        JOIN (SELECT MAX(date) AS md FROM prices WHERE symbol = ?) lp
        ON p.date = lp.md WHERE p.symbol = ?
    """, [sym, sym]).fetchone()
    wl_price = wl_price_row[0] if wl_price_row else None
    wl_date  = wl_price_row[1] if wl_price_row else None

    # LocalDB approach
    ldb_price_row = con.execute(
        "SELECT close, date FROM prices WHERE symbol = ? ORDER BY date DESC LIMIT 1",
        [sym]
    ).fetchone()
    ldb_price = ldb_price_row[0] if ldb_price_row else None
    ldb_date  = ldb_price_row[1] if ldb_price_row else None

    same = "YES" if wl_price == ldb_price else f"DIFF: wl={wl_price} ldb={ldb_price}"
    print(f"  {sym}: wl_date={wl_date} wl_price={wl_price}  |  ldb_date={ldb_date} ldb_price={ldb_price}  => {same}")

con.close()
print("\nDone.")
