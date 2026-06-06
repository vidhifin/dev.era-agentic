#!/usr/bin/env python3
"""
order_extract_full.py — STEP 2 of the order-book build.

Reads the downloaded PDFs (via order_pdf_manifest.csv), extracts text, runs
GPT-4o-mini to pull the NEW order value vs the TOTAL order book per filing, and
writes:
  - order_metrics.csv         : one row per filing (the granular extraction)
  - order_company_summary.csv : per company -> inflow_2024/25/26 + latest order book
Resumable (skips filings already in order_metrics.csv), parallel, cheap (~$0.30).

Run:
    cd "/Volumes/Crucial X9/ERA-Projects/order-book-pilot"
    pip install openai pypdf --quiet
    export OPENAI_API_KEY="sk-..."
    python3 order_extract_full.py

Env: MODEL(gpt-4o-mini) WORKERS(8) OUTDIR(order_pdfs)
"""
import os, sys, json, csv, time, hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import defaultdict
from openai import OpenAI
from pypdf import PdfReader

OUTDIR   = os.getenv("OUTDIR", "order_pdfs")
MANIFEST = "order_pdf_manifest.csv"
METRICS  = "order_metrics.csv"
SUMMARY  = "order_company_summary.csv"
MODEL    = os.getenv("MODEL", "gpt-4o-mini")
WORKERS  = int(os.getenv("WORKERS", "8"))
PRICE_IN, PRICE_OUT = 0.15, 0.60
client = OpenAI()

PROMPT = """You read ONE Indian stock-exchange order announcement (SEBI Reg 30 "Bagging/Receiving of orders/contracts"). Return JSON only:
- order_win (bool): true if it announces a NEW order/contract win.
- order_value_cr (number|null): value of THE NEW order(s), in INR crore. Convert: lakh/100, million*0.1, billion*100; USD at 83 INR/USD then to crore. null if not quantified.
- total_order_book_cr (number|null): ONLY if it states the company's TOTAL/cumulative order book, that figure in INR crore. Else null. Do NOT confuse with the new order value.
- counterparty (string): who placed the order, else "".
- scope (string, <=12 words).
- currency_original (string).
- confidence (number 0..1).
JSON only."""

def pdf_text(path):
    try:
        rd = PdfReader(path)
        return "\n".join((p.extract_text() or "") for p in rd.pages)[:14000]
    except Exception:
        return ""

def extract(text):
    for attempt in range(3):
        try:
            r = client.chat.completions.create(model=MODEL, response_format={"type":"json_object"},
                temperature=0, messages=[{"role":"system","content":PROMPT},{"role":"user","content":text}])
            return json.loads(r.choices[0].message.content), r.usage.prompt_tokens, r.usage.completion_tokens
        except Exception as e:
            last=e; time.sleep(2*(attempt+1))
    raise last

def main():
    rows = [r for r in csv.DictReader(open(MANIFEST)) if r["status"] in ("ok","cached") and r["file"]]
    print(f"{len(rows)} downloaded filings")
    done = set()
    if os.path.exists(METRICS):
        for r in csv.DictReader(open(METRICS)): done.add(r["doc_id"])
    def doc_id(r): return hashlib.md5((r["file"]).encode()).hexdigest()[:12]
    todo = [r for r in rows if doc_id(r) not in done]
    print(f"already done={len(done)}  to process={len(todo)}")

    new = not os.path.exists(METRICS)
    fo = open(METRICS, "a", newline="", encoding="utf-8"); w = csv.writer(fo)
    if new:
        w.writerow(["doc_id","symbol","company","date","year","order_win","order_value_cr",
                    "total_order_book_cr","counterparty","scope","currency","confidence","file"])

    t0=time.time(); itok=otok=0; n=0; errs=0; notext=0
    def work(r):
        path = os.path.join(OUTDIR, r["file"])
        txt = pdf_text(path)
        if len(txt.strip()) < 40:
            return r, None, 0, 0, True
        data, pt, ct = extract(txt)
        return r, data, pt, ct, False
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for fut in as_completed([ex.submit(work, r) for r in todo]):
            try:
                r, data, pt, ct, nt = fut.result()
                if nt:
                    notext+=1
                    w.writerow([doc_id(r),r["symbol"],r["company"],r["date"],(r["date"] or "")[:4],"", "", "", "", "no_text_layer","",0,r["file"]]); continue
                itok+=pt; otok+=ct; n+=1
                w.writerow([doc_id(r),r["symbol"],r["company"],r["date"],(r["date"] or "")[:4],
                            data.get("order_win"),data.get("order_value_cr"),data.get("total_order_book_cr"),
                            data.get("counterparty",""),data.get("scope",""),data.get("currency_original",""),
                            data.get("confidence",""),r["file"]])
                if n%200==0: fo.flush(); print(f"  {n}/{len(todo)}  ${itok/1e6*PRICE_IN+otok/1e6*PRICE_OUT:.2f}  {time.time()-t0:.0f}s")
            except Exception as e:
                errs+=1; print("  err:",str(e)[:70])
    fo.close()
    cost=itok/1e6*PRICE_IN+otok/1e6*PRICE_OUT
    print(f"\nEXTRACT DONE  ok={n}  no_text(scanned)={notext}  errors={errs}  cost=${cost:.3f}  time={time.time()-t0:.0f}s")

    # ---- aggregate per company ----
    inflow = defaultdict(lambda: defaultdict(float))   # sym -> year -> sum
    book   = {}                                         # sym -> (date, value)
    comp   = {}; nfil = defaultdict(int)
    for r in csv.DictReader(open(METRICS)):
        sym=r["symbol"]; comp[sym]=r["company"]; nfil[sym]+=1
        yr=r["year"]
        try: ov=float(r["order_value_cr"])
        except: ov=None
        if r["order_win"] in ("True","true","1") and ov: inflow[sym][yr]+=ov
        try: tb=float(r["total_order_book_cr"])
        except: tb=None
        if tb:
            if sym not in book or (r["date"]>book[sym][0]): book[sym]=(r["date"],tb)
    with open(SUMMARY,"w",newline="",encoding="utf-8") as f:
        w=csv.writer(f); w.writerow(["symbol","company","inflow_2024_cr","inflow_2025_cr","inflow_2026_cr","latest_order_book_cr","latest_book_date","n_filings"])
        for sym in sorted(comp):
            bk=book.get(sym,("",None))
            w.writerow([sym,comp[sym],round(inflow[sym].get("2024",0),1),round(inflow[sym].get("2025",0),1),
                        round(inflow[sym].get("2026",0),1), bk[1] if bk[1] else "", bk[0], nfil[sym]])
    print(f"Wrote {METRICS} and {SUMMARY}")
    print("\nTop 10 by 2025 inflow:")
    agg=sorted(comp, key=lambda s:-inflow[s].get('2025',0))[:10]
    for s in agg:
        print(f"  {s:12s} 2025={inflow[s].get('2025',0):>9,.0f}  2026={inflow[s].get('2026',0):>9,.0f}  book={book.get(s,('',0))[1] or '-'}")

if __name__=="__main__":
    main()
