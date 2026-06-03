#!/usr/bin/env python3
"""
forward_outlook_v2.py — SECTOR-AWARE forward-outlook extraction from concalls.

v2 vs v1: passes each company's sector and demands the sector-relevant KPIs
(bank -> loan/deposit growth/NIM; IT -> TCV/CC growth; FMCG -> volume; etc.),
and forbids generic filler (a `no_guidance` flag instead of "steady performance").

Needs a symbol->sector map. Dump it from india_market on the server:
    venv/bin/python3 - <<'P'
    import duckdb
    rows=duckdb.connect('india_market.duckdb',read_only=True).execute('SELECT symbol, sector FROM companies').fetchall()
    open('/tmp/sym_sector.csv','w').write('\\n'.join(f'{a},{b}' for a,b in rows))
    P
then copy sym_sector.csv next to this script.

Run:
    cd "/Volumes/Crucial X9/ERA-Projects/order-book-pilot"
    export OPENAI_API_KEY="sk-..."
    python3 forward_outlook_v2.py
"""
import os, sys, json, time, csv
from concurrent.futures import ThreadPoolExecutor, as_completed
import duckdb
from openai import OpenAI

HERE      = os.path.dirname(os.path.abspath(__file__))
DB        = os.path.join(HERE, "era_docs.duckdb")
SECMAP    = os.path.join(HERE, "sym_sector.csv")
OUT       = os.path.join(HERE, "forward_outlook_v2_results.csv")
N_COMPANIES = int(os.getenv("N_COMPANIES", "50"))
MODEL     = os.getenv("MODEL", "gpt-4o-mini")
WORKERS   = int(os.getenv("WORKERS", "8"))
MAXCHARS  = int(os.getenv("MAXCHARS", "110000"))
PRICE_IN, PRICE_OUT = 0.15, 0.60
client = OpenAI()

# sector keyword -> the KPIs to demand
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

def kpis_for(sector):
    s = (sector or "").lower()
    for keys, kpis in TEMPLATES:
        if any(k in s for k in keys):
            return kpis
    return DEFAULT_KPIS

def load_secmap():
    m = {}
    if os.path.exists(SECMAP):
        for line in open(SECMAP, encoding="utf-8"):
            if "," in line:
                sym, sec = line.rstrip("\n").split(",", 1)
                m[sym.strip().upper()] = sec.strip()
    return m

PROMPT = """You read ONE Indian company's latest earnings-call transcript.
Company sector: {sector}
Focus on these sector KPIs: {kpis}

Extract management's FORWARD-LOOKING guidance. Return JSON only:
- outlook: exactly one of "improving","stable","weakening","mixed"
- guidance (array): one item per QUANTIFIED forward statement, each {{"metric":...,"value":...,"period":...}}. Prioritise the sector KPIs above; include any other quantified forward guidance too. [] if none.
- highlights (array, <=3 short strings): the most important forward points management made.
- no_guidance (bool): true if management gave NO quantified forward guidance.

CRITICAL: extract ONLY what management actually said about the FUTURE. If they gave no quantified guidance, set guidance=[] and no_guidance=true — do NOT invent generic lines like "expects steady performance". JSON only."""

def extract(text, sector):
    r = client.chat.completions.create(
        model=MODEL, response_format={"type":"json_object"}, temperature=0,
        messages=[{"role":"system","content":PROMPT.format(sector=sector or "unknown", kpis=kpis_for(sector))},
                  {"role":"user","content":text[:MAXCHARS]}])
    return json.loads(r.choices[0].message.content), r.usage.prompt_tokens, r.usage.completion_tokens

def main():
    secmap = load_secmap()
    if not secmap:
        print(f"WARNING: {SECMAP} not found — running without sector (falls back to default KPIs).")
    con = duckdb.connect(DB, read_only=True)
    docs = con.execute("""
        WITH latest AS (SELECT symbol, doc_id, doc_date,
              ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY doc_date DESC) rn
              FROM doc_registry WHERE doc_type='concall')
        SELECT l.symbol, string_agg(c.text,' ' ORDER BY c.chunk_idx) AS doctext
        FROM latest l JOIN doc_chunks c ON c.doc_id=l.doc_id
        WHERE l.rn=1 GROUP BY l.symbol, l.doc_id ORDER BY l.symbol LIMIT ?""",[N_COMPANIES]).fetchall()
    print(f"v2 pilot: {len(docs)} companies, sector-aware, model={MODEL}")

    t0=time.time(); rows=[]; itok=otok=0; errs=0
    def work(d):
        sym, text = d
        sec = secmap.get(sym.upper(), "")
        data, pt, ct = extract(text or "", sec)
        return sym, sec, data, pt, ct
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for f in as_completed([ex.submit(work,d) for d in docs]):
            try:
                sym, sec, data, pt, ct = f.result(); itok+=pt; otok+=ct
                rows.append((sym, sec, data))
            except Exception as e:
                errs+=1; print("  err:", str(e)[:80])
    secs=time.time()-t0; cost=itok/1e6*PRICE_IN+otok/1e6*PRICE_OUT
    rows.sort(key=lambda x:x[0])
    with open(OUT,"w",newline="") as fo:
        w=csv.writer(fo); w.writerow(["symbol","sector","outlook","no_guidance","guidance","highlights"])
        for sym,sec,d in rows:
            w.writerow([sym,sec,d.get("outlook",""),d.get("no_guidance",""),
                        json.dumps(d.get("guidance",[]),ensure_ascii=False),
                        json.dumps(d.get("highlights",[]),ensure_ascii=False)])
    withg=sum(1 for _,_,d in rows if d.get("guidance"))
    print(f"\n=== v2 RESULTS ===")
    print(f"  companies={len(rows)} errors={errs}")
    print(f"  with quantified guidance: {withg}/{len(rows)}   (v1 was 20/49)")
    print(f"  time={secs:.1f}s  cost=${cost:.4f}  per-co=${cost/max(len(rows),1):.5f}  full-mkt(~1900)~${cost/max(len(rows),1)*1900:.1f}")
    print("\n  Banks/Financials (the v1 weak spot):")
    for sym,sec,d in rows:
        if any(k in (sec or '').lower() for k in ('bank','financ','nbfc')):
            g="; ".join(f"{x.get('metric')}={x.get('value')}({x.get('period')})" for x in (d.get('guidance') or [])[:4])
            print(f"   {sym:11s} {sec[:16]:16s} {g or '(no guidance)'}")
    print(f"\n  Wrote {OUT}")

if __name__=="__main__":
    main()
