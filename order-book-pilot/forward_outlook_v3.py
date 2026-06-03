#!/usr/bin/env python3
"""
forward_outlook_v3.py — sector-aware forward-outlook extraction with SMART
document selection.

v2 fed the "latest concall by date", which is often a 1-page intimation stub.
v3 instead feeds the *richest recent earnings doc* per company — the highest
token-count doc in the last ~9 months across doc_type in ('concall','General
Updates') that actually has chunks — which recovers real transcripts that were
mislabeled or not the latest-by-date.

Run:
    cd "/Volumes/Crucial X9/ERA-Projects/order-book-pilot"
    export OPENAI_API_KEY="sk-..."
    python3 forward_outlook_v3.py
Needs sym_sector.csv next to it (symbol,sector per line).
"""
import os, sys, json, time, csv
from concurrent.futures import ThreadPoolExecutor, as_completed
import duckdb
from openai import OpenAI

HERE   = os.path.dirname(os.path.abspath(__file__))
DB     = os.path.join(HERE, "era_docs.duckdb")
SECMAP = os.path.join(HERE, "sym_sector.csv")
OUT    = os.path.join(HERE, "forward_outlook_v3_results.csv")
N_COMPANIES = int(os.getenv("N_COMPANIES", "50"))
MODEL  = os.getenv("MODEL", "gpt-4o-mini")
WORKERS= int(os.getenv("WORKERS", "8"))
MAXCHARS = int(os.getenv("MAXCHARS", "110000"))
CUTOFF = os.getenv("CUTOFF", "2025-09-01")
MIN_TOK = int(os.getenv("MIN_TOK", "3000"))
PRICE_IN, PRICE_OUT = 0.15, 0.60
client = OpenAI()

TEMPLATES = [
    (("bank","financ","nbfc","lending"), "loan/advances growth, deposit growth, NIM, credit cost / asset-quality (GNPA, slippage) guidance, AUM growth"),
    (("insurance",),                      "premium growth (GWP/NBP/APE), VNB margin, AUM growth"),
    (("information technology","software","it serv"), "revenue growth guidance (constant currency), deal TCV / order book / bookings, EBIT margin guidance, attrition"),
    (("fast moving consumer","fmcg","consumer"), "volume growth, revenue growth, gross/EBITDA margin guidance, distribution expansion, pricing"),
    (("healthcare","pharma","hospital","life scien"), "revenue growth, US/ANDA approvals & launches, capacity/bed additions, R&D spend"),
    (("automobile","auto"),               "volume/dispatch growth, capacity, new launches, EBITDA margin guidance"),
    (("metal","mining"),                  "volume/production guidance, capacity expansion, realisation/spreads"),
    (("oil","gas","fuel"),                "volume, capacity, refining/marketing margins (GRM)"),
    (("realty","real estate"),            "pre-sales/bookings, project launches, collections, embedded margin"),
    (("power","utilit"),                  "capacity addition (MW), PLF/utilisation, regulated RoE"),
    (("telecom",),                        "ARPU, subscriber net-adds, data usage, capex"),
    (("capital goods","construction","infra","engineering","defence","railway"), "order book, order inflow/wins, execution/revenue guidance, EBITDA margin"),
    (("chemical",),                       "volume/capacity guidance, new product/molecule pipeline, realisation"),
    (("textile","forest","paper","cement","material"), "volume/capacity, realisation, margin guidance"),
]
DEFAULT_KPIS = "revenue growth, margin guidance, demand outlook"
def kpis_for(sec):
    s=(sec or "").lower()
    for keys,k in TEMPLATES:
        if any(x in s for x in keys): return k
    return DEFAULT_KPIS

def load_secmap():
    m={}
    if os.path.exists(SECMAP):
        for ln in open(SECMAP,encoding="utf-8"):
            if "," in ln:
                a,b=ln.rstrip("\n").split(",",1); m[a.strip().upper()]=b.strip()
    return m

PROMPT = """You read ONE Indian company's latest earnings-call transcript.
Company sector: {sector}
Focus on these sector KPIs: {kpis}

Extract management's FORWARD-LOOKING guidance. Return JSON only:
- outlook: exactly one of "improving","stable","weakening","mixed"
- guidance (array): one item per QUANTIFIED forward statement {{"metric":...,"value":...,"period":...}}. Prioritise the sector KPIs; include any other quantified forward guidance too. [] if none.
- highlights (array, <=3 short strings): the most important forward points.
- no_guidance (bool): true if NO quantified forward guidance was given.

CRITICAL: extract ONLY what management actually said about the FUTURE. If none, set guidance=[] and no_guidance=true — do NOT invent generic lines. JSON only."""

def extract(text, sector):
    r=client.chat.completions.create(model=MODEL,response_format={"type":"json_object"},temperature=0,
        messages=[{"role":"system","content":PROMPT.format(sector=sector or "unknown",kpis=kpis_for(sector))},
                  {"role":"user","content":text[:MAXCHARS]}])
    return json.loads(r.choices[0].message.content), r.usage.prompt_tokens, r.usage.completion_tokens

def main():
    secmap=load_secmap()
    if not secmap: print(f"WARNING: {SECMAP} missing — default KPIs only.")
    con=duckdb.connect(DB,read_only=True)
    docs=con.execute("""
        WITH cand AS (
          SELECT r.symbol, r.doc_id, r.raw_tokens,
                 ROW_NUMBER() OVER (PARTITION BY r.symbol ORDER BY r.raw_tokens DESC) rn
          FROM doc_registry r
          WHERE r.doc_type IN ('concall','General Updates')
            AND r.doc_date >= ? AND r.raw_tokens >= ?
            AND r.doc_id IN (SELECT DISTINCT doc_id FROM doc_chunks)
        )
        SELECT c.symbol, string_agg(ch.text,' ' ORDER BY ch.chunk_idx) AS doctext
        FROM cand c JOIN doc_chunks ch ON ch.doc_id=c.doc_id
        WHERE c.rn=1 GROUP BY c.symbol, c.doc_id ORDER BY c.symbol LIMIT ?""",
        [CUTOFF, MIN_TOK, N_COMPANIES]).fetchall()
    print(f"v3: {len(docs)} companies (richest recent earnings doc), model={MODEL}")

    t0=time.time(); rows=[]; itok=otok=0; errs=0
    def work(d):
        sym,text=d; sec=secmap.get(sym.upper(),"")
        data,pt,ct=extract(text or "",sec); return sym,sec,data,pt,ct
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for f in as_completed([ex.submit(work,d) for d in docs]):
            try:
                sym,sec,data,pt,ct=f.result(); itok+=pt; otok+=ct; rows.append((sym,sec,data))
            except Exception as e: errs+=1; print("  err:",str(e)[:80])
    secs=time.time()-t0; cost=itok/1e6*PRICE_IN+otok/1e6*PRICE_OUT
    rows.sort(key=lambda x:x[0])
    with open(OUT,"w",newline="") as fo:
        w=csv.writer(fo); w.writerow(["symbol","sector","outlook","no_guidance","guidance","highlights"])
        for sym,sec,d in rows:
            w.writerow([sym,sec,d.get("outlook",""),d.get("no_guidance",""),
                        json.dumps(d.get("guidance",[]),ensure_ascii=False),
                        json.dumps(d.get("highlights",[]),ensure_ascii=False)])
    withg=sum(1 for _,_,d in rows if d.get("guidance"))
    print(f"\n=== v3 RESULTS ===")
    print(f"  companies fed a real transcript: {len(rows)}  errors={errs}")
    print(f"  with quantified guidance       : {withg}/{len(rows)}   (v2 was 24/49)")
    print(f"  time={secs:.1f}s  cost=${cost:.4f}  full-mkt(~1900)~${cost/max(len(rows),1)*1900:.1f}")
    print("\n  Banks/Financials:")
    for sym,sec,d in rows:
        if any(k in (sec or '').lower() for k in ('bank','financ','nbfc')):
            g="; ".join(f"{x.get('metric')}={x.get('value')}({x.get('period')})" for x in (d.get('guidance') or [])[:4])
            print(f"   {sym:11s} {sec[:16]:16s} {g or '(no guidance)'}")
    print(f"\n  Wrote {OUT}")

if __name__=="__main__":
    main()
