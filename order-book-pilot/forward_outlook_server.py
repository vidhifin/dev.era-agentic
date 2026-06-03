#!/usr/bin/env python3
"""
forward_outlook_server.py — PRODUCTION forward-outlook extraction (server-side).

Reads era_docs.duckdb (concalls) + india_market.duckdb (sector) READ-ONLY, so it
runs safely while era-api is up. For every company with a usable recent earnings
transcript it extracts a sector-aware forward-outlook record with GPT-4o-mini and
appends to forward_outlook_results.csv. Resumable (skips symbols already in the
CSV). It does NOT write to era_docs — the load into a `forward_outlook` table is a
separate, fast step done in a maintenance window (see the printed instructions).

Run on the server:
    cd ~/era-agentic
    venv/bin/pip install openai --quiet
    export OPENAI_API_KEY="sk-..."
    venv/bin/python3 forward_outlook_server.py              # all companies
    # test first:  N_COMPANIES=30 venv/bin/python3 forward_outlook_server.py

Env: N_COMPANIES (0=all) MODEL(gpt-4o-mini) WORKERS(8) CUTOFF(2025-09-01)
     MIN_TOK(3000) MAXCHARS(110000) ERA_DOCS(era_docs.duckdb) MKT_DB(india_market.duckdb)
"""
import os, sys, json, time, csv
from concurrent.futures import ThreadPoolExecutor, as_completed
import duckdb
from openai import OpenAI

ERA_DOCS = os.getenv("ERA_DOCS", "era_docs.duckdb")
MKT_DB   = os.getenv("MKT_DB",   "india_market.duckdb")
OUT      = os.getenv("OUT", "forward_outlook_results.csv")
N_COMPANIES = int(os.getenv("N_COMPANIES", "0"))   # 0 = all
MODEL    = os.getenv("MODEL", "gpt-4o-mini")
WORKERS  = int(os.getenv("WORKERS", "8"))
CUTOFF   = os.getenv("CUTOFF", "2025-09-01")
MIN_TOK  = int(os.getenv("MIN_TOK", "3000"))
MAXCHARS = int(os.getenv("MAXCHARS", "110000"))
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
    last = None
    for attempt in range(3):
        try:
            r = client.chat.completions.create(
                model=MODEL, response_format={"type":"json_object"}, temperature=0,
                messages=[{"role":"system","content":PROMPT.format(sector=sector or "unknown", kpis=kpis_for(sector))},
                          {"role":"user","content":text[:MAXCHARS]}])
            return json.loads(r.choices[0].message.content), r.usage.prompt_tokens, r.usage.completion_tokens
        except Exception as e:
            last = e; time.sleep(2*(attempt+1))
    raise last

def main():
    # sector map (read-only)
    secmap = {}
    try:
        mk = duckdb.connect(MKT_DB, read_only=True)
        for s, sec in mk.execute("SELECT symbol, sector FROM companies").fetchall():
            secmap[str(s).upper()] = sec
        mk.close()
        print(f"sector map: {len(secmap)} companies")
    except Exception as e:
        print(f"WARNING: no sector map ({e}) — default KPIs only")

    con = duckdb.connect(ERA_DOCS, read_only=True)
    q = """
      WITH cand AS (
        SELECT r.symbol, r.doc_id, r.doc_date, r.raw_tokens,
               ROW_NUMBER() OVER (PARTITION BY r.symbol ORDER BY r.raw_tokens DESC) rn
        FROM doc_registry r
        WHERE r.doc_type IN ('concall','General Updates')
          AND r.doc_date >= ? AND r.raw_tokens >= ?
          AND r.doc_id IN (SELECT DISTINCT doc_id FROM doc_chunks))
      SELECT c.symbol, ANY_VALUE(c.doc_date) doc_date,
             string_agg(ch.text,' ' ORDER BY ch.chunk_idx) AS doctext
      FROM cand c JOIN doc_chunks ch ON ch.doc_id=c.doc_id
      WHERE c.rn=1 GROUP BY c.symbol, c.doc_id ORDER BY c.symbol"""
    docs = con.execute(q, [CUTOFF, MIN_TOK]).fetchall()
    if N_COMPANIES: docs = docs[:N_COMPANIES]

    done = set()
    if os.path.exists(OUT):
        for row in csv.DictReader(open(OUT)):
            done.add(row["symbol"])
    todo = [d for d in docs if d[0] not in done]
    print(f"candidates={len(docs)}  already done={len(done)}  to process={len(todo)}")
    if not todo:
        print("nothing to do."); return

    new = not os.path.exists(OUT)
    fo = open(OUT, "a", newline="")
    w = csv.writer(fo)
    if new:
        w.writerow(["symbol","sector","transcript_date","outlook","no_guidance","guidance","highlights","extracted_at"])

    t0=time.time(); itok=otok=0; n=0; errs=0
    def work(d):
        sym, date, text = d
        sec = secmap.get(sym.upper(), "")
        data, pt, ct = extract(text or "", sec)
        return sym, sec, date, data, pt, ct
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for f in as_completed([ex.submit(work, d) for d in todo]):
            try:
                sym, sec, date, data, pt, ct = f.result()
                itok+=pt; otok+=ct; n+=1
                w.writerow([sym, sec, date, data.get("outlook",""), data.get("no_guidance",""),
                            json.dumps(data.get("guidance",[]), ensure_ascii=False),
                            json.dumps(data.get("highlights",[]), ensure_ascii=False),
                            time.strftime("%Y-%m-%d %H:%M:%S")])
                if n % 50 == 0:
                    fo.flush(); print(f"  {n}/{len(todo)}  ${itok/1e6*PRICE_IN+otok/1e6*PRICE_OUT:.2f}  {time.time()-t0:.0f}s")
            except Exception as e:
                errs+=1; print("  err:", str(e)[:80])
    fo.close()
    cost = itok/1e6*PRICE_IN + otok/1e6*PRICE_OUT
    print(f"\nDONE  processed={n}  errors={errs}  time={time.time()-t0:.0f}s  cost=${cost:.3f}")
    print(f"Wrote {OUT}")
    print("\nNEXT — load into era_docs in a maintenance window:")
    print("  pm2 stop era-api")
    print("  venv/bin/python3 -c \"import duckdb; c=duckdb.connect('era_docs.duckdb');"
          " c.execute('CREATE OR REPLACE TABLE forward_outlook AS SELECT * FROM read_csv_auto(\\'forward_outlook_results.csv\\', header=true)');"
          " print(c.execute('SELECT COUNT(*) FROM forward_outlook').fetchone()); c.close()\"")
    print("  pm2 restart era-api")

if __name__ == "__main__":
    main()
