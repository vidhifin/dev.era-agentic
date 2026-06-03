#!/usr/bin/env python3
"""
order_signals.py — STEP 4: order-book ratios vs market data, stored as-is.
v2: adds same-period YoY (Jan-May 26 vs Jan-May 25 from order_metrics) and a
quality flag (review_high_ratio / review_microcap) so extraction-error extremes
don't pose as signal.

Run on the server:
    cd ~/era-agentic
    venv/bin/python3 order_signals.py
Writes order_signals.csv. Read-only on both DBs.
"""
import duckdb, csv, statistics as st

con = duckdb.connect()
con.execute("ATTACH 'era_docs.duckdb' AS docs (READ_ONLY)")
con.execute("ATTACH 'india_market.duckdb' AS mkt (READ_ONLY)")

metrics = [r[0] for r in con.execute("SELECT DISTINCT metric FROM mkt.sector_benchmarks").fetchall()]
pe_metric = 'pe_median' if 'pe_median' in metrics else metrics[0]

# same-period inflow (Jan-May) per year, from per-filing order_metrics
sp = {}
for sym, jm25, jm26 in con.execute("""
    SELECT symbol,
      SUM(CASE WHEN order_win AND CAST(date AS VARCHAR)>='2025-01-01' AND CAST(date AS VARCHAR)<='2025-05-31'
               THEN COALESCE(TRY_CAST(order_value_cr AS DOUBLE),0) ELSE 0 END) jm25,
      SUM(CASE WHEN order_win AND CAST(date AS VARCHAR)>='2026-01-01' AND CAST(date AS VARCHAR)<='2026-05-31'
               THEN COALESCE(TRY_CAST(order_value_cr AS DOUBLE),0) ELSE 0 END) jm26
    FROM docs.order_metrics GROUP BY symbol""").fetchall():
    sp[sym] = (jm25, jm26)

rows = con.execute(f"""
WITH lf AS (SELECT symbol, revenue, net_profit, shares_outstanding,
            ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY year DESC) rn
            FROM mkt.financials WHERE period='annual'),
fin AS (SELECT symbol, revenue, net_profit, shares_outstanding FROM lf WHERE rn=1),
lp AS (SELECT symbol, close, ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) rn FROM mkt.prices),
price AS (SELECT symbol, close FROM lp WHERE rn=1),
pem AS (SELECT sector, value AS pe_median FROM mkt.sector_benchmarks WHERE metric = ?)
SELECT s.symbol, COALESCE(c.company_name, s.company) company, c.sector,
       price.close, fin.shares_outstanding, fin.revenue, fin.net_profit,
       s.latest_order_book_cr, s.latest_book_date,
       s.inflow_2025_cr, s.inflow_2026_cr, s.n_filings, pem.pe_median
FROM docs.order_company_summary s
LEFT JOIN mkt.companies c ON c.symbol = s.symbol
LEFT JOIN fin   ON fin.symbol   = s.symbol
LEFT JOIN price ON price.symbol = s.symbol
LEFT JOIN pem   ON pem.sector   = c.sector
""", [pe_metric]).fetchall()

base = ["symbol","company","sector","close","shares","revenue_cr","net_profit_cr",
        "order_book_cr","book_date","inflow_2025","inflow_2026","n_filings","sector_pe_median"]
def n(x):
    try: return float(x)
    except: return None

out=[]
for r in rows:
    d=dict(zip(base,r))
    close=n(d["close"]); sh=n(d["shares"]); rev=n(d["revenue_cr"]); npf=n(d["net_profit_cr"])
    book=n(d["order_book_cr"]); i25=n(d["inflow_2025"]); pem=n(d["sector_pe_median"])
    jm25,jm26 = sp.get(d["symbol"],(0,0))
    mcap = close*sh/1e7 if (close and sh) else None
    pe   = mcap/npf if (mcap and npf and npf>0) else None
    rec=dict(d)
    rec["mcap_cr"]           = round(mcap,1) if mcap else None
    rec["pe"]                = round(pe,1) if pe else None
    rec["pe_vs_sector"]      = round(pe/pem,2) if (pe and pem and pem>0) else None
    rec["book_pct_mcap"]     = round(book/mcap*100,1) if (book and mcap) else None
    rec["book_x_revenue"]    = round(book/rev,2) if (book and rev and rev>0) else None
    rec["inflow25_pct_mcap"] = round(i25/mcap*100,1) if (i25 and mcap) else None
    rec["yoy_same_period"]   = round(jm26/jm25,2) if (jm25 and jm25>0) else None   # Jan-May 26 vs 25
    rec["book_to_bill"]      = round(i25/rev,2) if (i25 and rev and rev>0) else None
    # quality flag
    bm=rec["book_pct_mcap"]; im=rec["inflow25_pct_mcap"]
    if (bm and bm>200) or (im and im>200): rec["quality"]="review_high_ratio"
    elif mcap and mcap<200:                rec["quality"]="review_microcap"
    else:                                   rec["quality"]="ok"
    out.append(rec)

allcols = base + ["mcap_cr","pe","pe_vs_sector","book_pct_mcap","book_x_revenue",
                  "inflow25_pct_mcap","yoy_same_period","book_to_bill","quality"]
with open("order_signals.csv","w",newline="") as f:
    w=csv.DictWriter(f,fieldnames=allcols); w.writeheader()
    for rec in out: w.writerow(rec)

def spread(name, vals):
    vals=[v for v in vals if v is not None]; vals.sort()
    if not vals: print(f"  {name}: (none)"); return
    q=st.quantiles(vals,n=4) if len(vals)>=4 else [vals[0],vals[len(vals)//2],vals[-1]]
    print(f"  {name}: n={len(vals)}  min={vals[0]:.1f}  p25={q[0]:.1f}  med={q[1]:.1f}  p75={q[2]:.1f}  max={vals[-1]:.1f}")

q = {k:sum(1 for r in out if r['quality']==k) for k in ('ok','review_high_ratio','review_microcap')}
print(f"=== {len(out)} cos | stated book={sum(1 for r in out if r['book_pct_mcap'] is not None)} | "
      f"quality ok={q['ok']} review_high={q['review_high_ratio']} microcap={q['review_microcap']} ===\n")
print("DISTRIBUTIONS:")
spread("book % of mcap      ", [r['book_pct_mcap'] for r in out])
spread("2025 inflow % mcap  ", [r['inflow25_pct_mcap'] for r in out])
spread("YoY same-period(26/25)", [r['yoy_same_period'] for r in out])
spread("P/E vs sector       ", [r['pe_vs_sector'] for r in out])

print("\n'GOLD DUST' (quality=ok only): strong forward book AND P/E < sector:")
cand=[r for r in out if r['quality']=='ok']
for r in sorted(cand, key=lambda r:-(r['book_pct_mcap'] or r['inflow25_pct_mcap'] or 0)):
    strong=(r['book_pct_mcap'] or 0)>=30 or (r['inflow25_pct_mcap'] or 0)>=30
    cheap=r['pe_vs_sector'] is not None and r['pe_vs_sector']<1
    if strong and cheap:
        m=r['book_pct_mcap'] if r['book_pct_mcap'] else r['inflow25_pct_mcap']
        tag="book" if r['book_pct_mcap'] else "inflow"
        yoy=f" YoY {r['yoy_same_period']}x" if r['yoy_same_period'] else ""
        print(f"   {r['symbol']:11s} {tag} {m}% mcap | P/E {r['pe']} vs {r['sector_pe_median']}{yoy} | {str(r['sector'])[:16]}")
print("\nWrote order_signals.csv")
