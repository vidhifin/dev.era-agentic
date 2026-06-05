

import sys
import math
import os

# ── Load .env to pick up MOTHERDUCK_TOKEN ─────────────────────────────────────
_ENV_PATH = r"c:\Users\Keerti A M\Documents\era-agentic\era-agentic\era-server\.env"
if os.path.exists(_ENV_PATH):
    with open(_ENV_PATH) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip(); val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val

TOKEN   = os.environ.get("MOTHERDUCK_TOKEN", "").strip()
DB_NAME = os.environ.get("MOTHERDUCK_DB", "india_market_updated_13052026").strip()
DB_MODE = os.environ.get("DB_MODE", "local").strip().lower()

SYMBOLS = ["INFY", "TCS", "HDFCBANK", "RELIANCE", "TATAMOTORS"]

try:
    import duckdb
except ImportError:
    print("ERROR: duckdb not installed. Run: pip install duckdb")
    sys.exit(1)

# ── Connect ───────────────────────────────────────────────────────────────────
if DB_MODE == "online" and TOKEN:
    os.environ["motherduck_token"] = TOKEN
    CONN_STR = f"md:{DB_NAME}"
    print(f"Connecting to MotherDuck: {CONN_STR}")
    con = duckdb.connect(CONN_STR)
else:
    LOCAL_DB = r"c:\Users\Keerti A M\Documents\era-agentic\era-agentic\india_market.duckdb"
    print(f"Connecting to local DB: {LOCAL_DB}")
    con = duckdb.connect(LOCAL_DB, read_only=True)

# Quick schema check
tables = [t[0] for t in con.execute("SHOW TABLES").fetchall()]
print(f"Tables available: {tables}\n")

if "companies" not in tables:
    print("ERROR: 'companies' table not found — wrong DB or empty file.")
    con.close()
    sys.exit(1)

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
        print(f"    {k:22s}: {d[k]}")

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

    # Latest price — LocalDBFetcher uses ORDER BY date DESC LIMIT 1
    price_row = con.execute(
        "SELECT close, date FROM prices WHERE symbol = ? ORDER BY date DESC LIMIT 1",
        [sym]
    ).fetchone()
    price = sf(price_row[0]) if price_row else None
    price_date = price_row[1] if price_row else None
    print(f"    {'price (ORDER BY date DESC LIM 1)':38s}: {price}  (date: {price_date})")

    # Latest annual financials with non-null EPS — identical WHERE clause as watchlist
    fin_row = con.execute("""
        SELECT year, eps, equity, debt, shares_outstanding, net_profit, depreciation_amortisation
        FROM financials
        WHERE symbol = ? AND period = 'annual' AND eps IS NOT NULL
        ORDER BY year DESC LIMIT 1
    """, [sym]).fetchone()

    if fin_row:
        yr, eps, equity, debt, shares, np_, da = fin_row
        print(f"    {'fin_year':38s}: {yr}")
        print(f"    {'eps':38s}: {sf(eps)}")
        print(f"    {'equity':38s}: {sf(equity)}")
        print(f"    {'debt':38s}: {sf(debt)}")
        print(f"    {'shares_outstanding':38s}: {shares}")
        print(f"    {'net_profit':38s}: {sf(np_)}")
        print(f"    {'depreciation_amortisation':38s}: {sf(da)}")

        # Computed metrics
        pe = sf(price / eps) if (price and eps and eps != 0) else None
        mc = sf(shares * price / 1e7) if (shares and price) else None
        roce_num = (np_ or 0) + (da or 0)
        roce_den = (equity or 0) + (debt or 0)
        roce = sf(roce_num / roce_den * 100) if roce_den and roce_den != 0 else None
        print(f"    {'pe (price/eps)':38s}: {pe}")
        print(f"    {'market_cap_cr (shares*price/1e7)':38s}: {mc}")
        print(f"    {'roce ((np+da)/(eq+debt)*100)':38s}: {roce}")

        ldb_data[sym] = {
            "price": price, "year": yr, "eps": sf(eps),
            "equity": sf(equity), "debt": sf(debt),
            "shares": shares, "np": sf(np_), "da": sf(da),
            "pe": pe, "market_cap_cr": mc, "roce": roce
        }
    else:
        print(f"    NO annual financials with non-null EPS found")
        ldb_data[sym] = {"price": price}

    # Dividend yield from corporate_actions (same window as watchlist: last 12m)
    div_row = con.execute("""
        SELECT SUM(value)
        FROM corporate_actions
        WHERE symbol = ? AND action_type = 'dividend'
          AND YEAR(date) >= YEAR(current_date) - 1
    """, [sym]).fetchone()
    div_sum = div_row[0] if div_row else None
    div_yld = sf(div_sum / price * 100) if (div_sum and price and price > 0) else None
    print(f"    {'div_yld (sum/price*100)':38s}: {div_yld}  (div_sum={sf(div_sum)})")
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

header = f"{'Symbol':12s} {'Metric':18s} {'Watchlist':>15s} {'LocalDBFetcher':>15s} {'Match?':>20s}"
print(header)
print("-" * len(header))

all_match = True
diffs = []
for sym in SYMBOLS:
    wl  = wl_data.get(sym, {})
    ldb = ldb_data.get(sym, {})
    for label, wl_key, ldb_key in COMPARE_FIELDS:
        wv = wl.get(wl_key)
        lv = ldb.get(ldb_key)
        if wv is None and lv is None:
            match = "YES (both None)"
        elif wv is None or lv is None:
            match = "DIFF (one None)"
            all_match = False
            diffs.append((sym, label, wv, lv, "one is None"))
        elif abs(float(wv) - float(lv)) < 0.015:
            match = "YES"
        else:
            delta = abs(float(wv) - float(lv))
            match = f"DIFF (delta={delta:.2f})"
            all_match = False
            diffs.append((sym, label, wv, lv, f"delta={delta:.2f}"))
        print(f"{sym:12s} {label:18s} {str(wv):>15s} {str(lv):>15s} {match:>20s}")
    print()

print("=" * 80)
if all_match:
    print("CONCLUSION: All compared metrics MATCH between watchlist CTE and LocalDBFetcher.")
else:
    print("CONCLUSION: Some metrics DIFFER.")
    print("\nDifferences summary:")
    for sym, label, wv, lv, reason in diffs:
        print(f"  {sym} / {label}: watchlist={wv}, localdb={lv} ({reason})")
print("=" * 80)

# ─────────────────────────────────────────────────────────────────────────────
# PART D — Price source comparison (exact query each uses)
# ─────────────────────────────────────────────────────────────────────────────
print("\nPART D: Price source — MAX(date) JOIN vs ORDER BY date DESC LIMIT 1")
for sym in SYMBOLS:
    # Watchlist approach: JOIN on MAX(date) per symbol in the symbols list
    wl_price_row = con.execute("""
        SELECT p.close, p.date FROM prices p
        JOIN (SELECT MAX(date) AS md FROM prices WHERE symbol = ?) lp
        ON p.date = lp.md WHERE p.symbol = ?
    """, [sym, sym]).fetchone()
    wl_p = wl_price_row[0] if wl_price_row else None
    wl_d  = wl_price_row[1] if wl_price_row else None

    # LocalDB approach
    ldb_price_row = con.execute(
        "SELECT close, date FROM prices WHERE symbol = ? ORDER BY date DESC LIMIT 1",
        [sym]
    ).fetchone()
    ldb_p = ldb_price_row[0] if ldb_price_row else None
    ldb_d  = ldb_price_row[1] if ldb_price_row else None

    same = "MATCH" if wl_p == ldb_p else f"DIFF wl={wl_p} ldb={ldb_p}"
    print(f"  {sym:12s}: wl({wl_d})={wl_p}   ldb({ldb_d})={ldb_p}  => {same}")

# ─────────────────────────────────────────────────────────────────────────────
# PART E — Financials year selection
# ─────────────────────────────────────────────────────────────────────────────
print("\nPART E: Annual financials year each engine picks")
print("(Both filter: period='annual', eps IS NOT NULL, then take MAX(year) / ORDER BY year DESC LIMIT 1)")
for sym in SYMBOLS:
    wl_yr = con.execute("""
        SELECT MAX(year) FROM financials
        WHERE symbol = ? AND period = 'annual' AND eps IS NOT NULL
    """, [sym]).fetchone()
    wl_yr = wl_yr[0] if wl_yr else None
    ldb_yr = ldb_data.get(sym, {}).get("year")
    same = "MATCH" if wl_yr == ldb_yr else f"DIFF wl={wl_yr} ldb={ldb_yr}"
    print(f"  {sym:12s}: watchlist_MAX={wl_yr}  localdb_year={ldb_yr}  => {same}")

# ─────────────────────────────────────────────────────────────────────────────
# PART F — Raw financials for TATAMOTORS (known gap — no annual data in DB)
# ─────────────────────────────────────────────────────────────────────────────
print("\nPART F: TATAMOTORS — check what's actually in financials table")
rows = con.execute("""
    SELECT year, period, quarter, eps, net_profit, shares_outstanding
    FROM financials WHERE symbol = 'TATAMOTORS'
    ORDER BY year DESC, quarter DESC LIMIT 10
""").fetchall()
if rows:
    print(f"  {'year':6} {'period':8} {'qtr':5} {'eps':12} {'net_profit':14} {'shares':20}")
    for r in rows:
        print(f"  {str(r[0]):6} {str(r[1]):8} {str(r[2]):5} {str(r[3]):12} {str(r[4]):14} {str(r[5]):20}")
else:
    print("  No records found for TATAMOTORS in financials table.")

con.close()
print("\nDone.")
