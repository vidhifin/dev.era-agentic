#!/usr/bin/env python3
"""
forward_outlook_pilot.py — extract a sector-aware FORWARD OUTLOOK from each
company's latest concall (earnings call) transcript, using GPT-4o-mini.

This is the "insights for the 87%" pilot: the source docs are already ingested
and embedded in era_docs (concall/AR/corp_ann), so this is pure extraction — no
scraping. Works on whatever companies have a concall in the given DB.

Run (on your Mac, key stays local):
    cd "/Volumes/Crucial X9/ERA-Projects/order-book-pilot"
    pip install openai duckdb --quiet
    export OPENAI_API_KEY="sk-..."
    python3 forward_outlook_pilot.py            # uses era_docs.duckdb in this folder

Env knobs:  N_COMPANIES (default 50)  MODEL (default gpt-4o-mini)  WORKERS (default 8)
            MAXCHARS (default 110000 ~ 28k tokens of the transcript)
"""
import os, sys, json, time, csv
from concurrent.futures import ThreadPoolExecutor, as_completed
import duckdb
from openai import OpenAI

HERE      = os.path.dirname(os.path.abspath(__file__))
DB        = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "era_docs.duckdb")
OUT       = os.path.join(HERE, "forward_outlook_results.csv")
N_COMPANIES = int(os.getenv("N_COMPANIES", "50"))
MODEL     = os.getenv("MODEL", "gpt-4o-mini")
WORKERS   = int(os.getenv("WORKERS", "8"))
MAXCHARS  = int(os.getenv("MAXCHARS", "110000"))
PRICE_IN, PRICE_OUT = 0.15, 0.60   # gpt-4o-mini, USD / 1M tokens

client = OpenAI()

PROMPT = """You read ONE Indian company's latest earnings-call (concall) transcript and extract management's FORWARD-LOOKING outlook. Return JSON only.

Keys:
- sector_guess (string): the company's business/sector, inferred from the call.
- outlook (string): exactly one of "improving","stable","weakening","mixed".
- summary (string, <=30 words): management's forward view in plain words.
- guidance (array): one item per QUANTIFIED forward guidance management gave, each {"metric":..., "value":..., "period":...}. Examples: {"metric":"revenue growth","value":"12-14%","period":"FY27"}; {"metric":"loan growth","value":"~18%","period":"FY26"}; {"metric":"volume growth","value":"high single digit","period":"FY26"}; {"metric":"deal TCV","value":"$2.1bn","period":"Q4"}. Empty [] if none.
- key_drivers (array of <=3 short strings): what management said will drive future performance.
- confidence (number 0..1).

Extract ONLY what management actually said about the FUTURE. JSON only."""

def extract(text):
    r = client.chat.completions.create(
        model=MODEL,
        response_format={"type": "json_object"},
        temperature=0,
        messages=[{"role": "system", "content": PROMPT},
                  {"role": "user", "content": text[:MAXCHARS]}],
    )
    return json.loads(r.choices[0].message.content), r.usage.prompt_tokens, r.usage.completion_tokens

def main():
    if not os.path.exists(DB):
        sys.exit(f"DB not found: {DB}")
    con = duckdb.connect(DB, read_only=True)
    docs = con.execute("""
        WITH latest AS (
          SELECT symbol, doc_id, doc_date,
                 ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY doc_date DESC) rn
          FROM doc_registry WHERE doc_type='concall'
        )
        SELECT l.symbol, ANY_VALUE(l.doc_date) doc_date,
               string_agg(c.text, ' ' ORDER BY c.chunk_idx) AS doctext
        FROM latest l JOIN doc_chunks c ON c.doc_id = l.doc_id
        WHERE l.rn = 1
        GROUP BY l.symbol, l.doc_id
        ORDER BY l.symbol
        LIMIT ?""", [N_COMPANIES]).fetchall()
    print(f"Pilot: {len(docs)} companies (latest concall each), model={MODEL}, workers={WORKERS}")

    t0 = time.time(); rows = []; in_tok = out_tok = 0; errs = 0
    def work(d):
        sym, date, text = d
        data, pt, ct = extract(text or "")
        return sym, date, data, pt, ct
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for fut in as_completed([ex.submit(work, d) for d in docs]):
            try:
                sym, date, data, pt, ct = fut.result()
                in_tok += pt; out_tok += ct
                rows.append((sym, date, data))
            except Exception as e:
                errs += 1; print("  err:", str(e)[:80])
    secs = time.time() - t0
    cost = in_tok/1e6*PRICE_IN + out_tok/1e6*PRICE_OUT

    rows.sort(key=lambda x: x[0])
    with open(OUT, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol","concall_date","sector_guess","outlook","summary","guidance","key_drivers","confidence"])
        for sym, date, d in rows:
            w.writerow([sym, date, d.get("sector_guess",""), d.get("outlook",""),
                        d.get("summary",""), json.dumps(d.get("guidance",[]), ensure_ascii=False),
                        json.dumps(d.get("key_drivers",[]), ensure_ascii=False), d.get("confidence","")])

    have_guid = sum(1 for _,_,d in rows if d.get("guidance"))
    print(f"\n=== RESULTS ===")
    print(f"  companies processed : {len(rows)}  (errors: {errs})")
    print(f"  with >=1 quantified guidance : {have_guid}/{len(rows)}")
    print(f"  wall-clock : {secs:.1f}s   tokens in={in_tok:,} out={out_tok:,}")
    print(f"  REAL cost : ${cost:.4f}   per-company ${cost/max(len(rows),1):.5f}")
    print(f"  => full market (~1,900 concalls) ~ ${cost/max(len(rows),1)*1900:.1f}")
    print(f"\n  SAMPLE (first 8):")
    for sym, date, d in rows[:8]:
        g = "; ".join(f"{x.get('metric')}={x.get('value')}({x.get('period')})" for x in (d.get('guidance') or [])[:3])
        print(f"   {sym:12s} [{d.get('outlook','?'):9s}] {d.get('sector_guess','')[:18]:18s} {d.get('summary','')[:70]}")
        if g: print(f"                guidance: {g}")
    print(f"\n  Wrote {OUT}")

if __name__ == "__main__":
    main()
