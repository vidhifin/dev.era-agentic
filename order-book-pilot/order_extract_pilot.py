#!/usr/bin/env python3
"""
order_extract_pilot.py — measure cost/time/quality of LLM order-book extraction.

Pulls NSE order-bagging announcements from the era_docs DuckDB, extracts a
structured record per filing with GPT-4o-mini, aggregates per company, and
reports REAL tokens / cost / wall-clock time + a sample for quality review.

Run (on your Mac, key stays local). The DB and the results CSV live next to
this script on the SSD:
    cd "/Volumes/Crucial X9/ERA-Projects/order-book-pilot"
    pip install openai duckdb --quiet
    export OPENAI_API_KEY="sk-..."
    python3 order_extract_pilot.py            # uses era_docs.duckdb in this folder

Env knobs:  N_COMPANIES (default 50)  MODEL (default gpt-4o-mini)  WORKERS (default 8)
"""
import os, sys, json, time, csv
from concurrent.futures import ThreadPoolExecutor, as_completed
import duckdb
from openai import OpenAI

HERE      = os.path.dirname(os.path.abspath(__file__))
DB        = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "era_docs.duckdb")
OUT       = os.path.join(HERE, "order_pilot_results.csv")
N_COMPANIES = int(os.getenv("N_COMPANIES", "50"))
MODEL     = os.getenv("MODEL", "gpt-4o-mini")
WORKERS   = int(os.getenv("WORKERS", "8"))
# GPT-4o-mini pricing (USD per 1M tokens)
PRICE_IN, PRICE_OUT = 0.15, 0.60

client = OpenAI()  # reads OPENAI_API_KEY

PROMPT = """You read ONE Indian stock-exchange order announcement (SEBI Reg 30 "Bagging/Receiving of orders/contracts") and return JSON only.

Return exactly these keys:
- order_win (bool): true if this announces a NEW order/contract win, else false.
- order_value_cr (number|null): value of THE NEW order(s) announced, in INR crore. Convert units: lakh/100, million*0.1, billion*100; if USD, convert at 83 INR/USD then to crore. Use null if not quantified.
- total_order_book_cr (number|null): ONLY if the text states the company's TOTAL/cumulative order book/backlog, that figure in INR crore. Else null. Do NOT confuse this with the new order value.
- counterparty (string): who placed the order (client), else "".
- scope (string): <=12 word description of the work.
- currency_original (string): e.g. "INR", "USD", or "".
- confidence (number): 0..1 your confidence in order_value_cr.

JSON only, no prose."""

def extract(text):
    r = client.chat.completions.create(
        model=MODEL,
        response_format={"type": "json_object"},
        temperature=0,
        messages=[{"role": "system", "content": PROMPT},
                  {"role": "user", "content": text[:12000]}],
    )
    data = json.loads(r.choices[0].message.content)
    u = r.usage
    return data, u.prompt_tokens, u.completion_tokens

def main():
    if not os.path.exists(DB):
        sys.exit(f"DB not found: {DB}\nMove era_docs.duckdb into this folder, or pass the path as arg 1.")
    con = duckdb.connect(DB, read_only=True)
    syms = [r[0] for r in con.execute("""
        SELECT symbol FROM order_ann_registry WHERE raw_tokens IS NOT NULL
        GROUP BY symbol ORDER BY COUNT(*) DESC LIMIT ?""", [N_COMPANIES]).fetchall()]
    docs = con.execute("""
        SELECT r.doc_id, r.symbol, ANY_VALUE(r.company) company, ANY_VALUE(r.doc_date) doc_date,
               string_agg(c.text, ' ' ORDER BY c.chunk_idx) AS doctext
        FROM order_ann_registry r JOIN order_ann_chunks c USING (doc_id)
        WHERE r.symbol IN ({}) GROUP BY r.doc_id, r.symbol
        """.format(",".join("?"*len(syms))), syms).fetchall()
    print(f"Pilot: {len(syms)} companies, {len(docs)} filings, model={MODEL}, workers={WORKERS}")

    t0 = time.time(); rows = []; in_tok = out_tok = 0; errs = 0
    def work(d):
        doc_id, sym, company, date, body = d
        data, pt, ct = extract(body or "")
        return sym, company, date, data, pt, ct
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for fut in as_completed([ex.submit(work, d) for d in docs]):
            try:
                sym, company, date, data, pt, ct = fut.result()
                in_tok += pt; out_tok += ct
                rows.append((sym, company, date, data))
            except Exception as e:
                errs += 1; print("  err:", str(e)[:80])
    secs = time.time() - t0
    cost = in_tok/1e6*PRICE_IN + out_tok/1e6*PRICE_OUT

    # aggregate per company
    agg = {}
    for sym, company, date, d in rows:
        a = agg.setdefault(sym, {"company": company, "inflow_cr": 0.0, "book_cr": None, "n": 0})
        a["n"] += 1
        if d.get("order_win") and isinstance(d.get("order_value_cr"), (int, float)):
            a["inflow_cr"] += d["order_value_cr"]
        if isinstance(d.get("total_order_book_cr"), (int, float)):
            a["book_cr"] = d["total_order_book_cr"]  # latest seen

    with open(OUT, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "company", "ttm_inflow_cr", "stated_order_book_cr", "n_filings"])
        for sym, a in sorted(agg.items(), key=lambda x: -x[1]["inflow_cr"]):
            w.writerow([sym, a["company"], round(a["inflow_cr"], 1),
                        a["book_cr"] if a["book_cr"] is not None else "", a["n"]])

    print(f"\n=== RESULTS ===")
    print(f"  filings processed : {len(rows)}  (errors: {errs})")
    print(f"  wall-clock time   : {secs:.1f}s  ({len(rows)/max(secs,0.1):.1f} filings/sec)")
    print(f"  tokens            : in={in_tok:,}  out={out_tok:,}")
    print(f"  REAL cost         : ${cost:.4f}   (=> x2 for 2025+2026 ~ ${cost*2:.3f})")
    print(f"  per-company       : ${cost/max(len(syms),1):.5f}")
    print(f"\n  Top 12 by extracted order inflow (INR cr):")
    for sym, a in sorted(agg.items(), key=lambda x: -x[1]["inflow_cr"])[:12]:
        bk = f"{a['book_cr']:,.0f}" if a["book_cr"] else "-"
        print(f"   {sym:12s} inflow={a['inflow_cr']:>10,.0f}  book={bk:>10}  ({a['n']})  {a['company'][:30]}")
    print(f"\n  Wrote {OUT}")

if __name__ == "__main__":
    main()
