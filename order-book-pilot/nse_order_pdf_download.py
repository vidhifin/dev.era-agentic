#!/usr/bin/env python3
"""
nse_order_pdf_download.py — STEP 1 of the order-book build.

Reads order_bagging_results.json (the scan output: {symbol:{company,count,
announcements:[{date,subject,url}]}}), downloads every announcement PDF into
./order_pdfs/, and writes order_pdf_manifest.csv. Resumable (skips files already
present) and polite (sleeps between hits) so NSE doesn't throttle.

Run on your Mac (NSE allows your IP):
    cd "/Volumes/Crucial X9/ERA-Projects/order-book-pilot"
    cp "../era-agentic/order_bagging_results.json" .     # if not already here
    pip install requests --quiet
    python3 nse_order_pdf_download.py

Env: JSON (default order_bagging_results.json)  OUTDIR (default order_pdfs)  SLEEP (default 0.6)
"""
import os, sys, json, csv, time, hashlib
import requests

JSON   = os.getenv("JSON", "order_bagging_results.json")
OUTDIR = os.getenv("OUTDIR", "order_pdfs")
MANIFEST = "order_pdf_manifest.csv"
SLEEP  = float(os.getenv("SLEEP", "0.6"))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
    "Accept": "application/pdf,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

def make_session():
    s = requests.Session(); s.headers.update(HEADERS)
    try: s.get("https://www.nseindia.com", timeout=15)
    except Exception: pass
    return s

def main():
    if not os.path.exists(JSON):
        sys.exit(f"{JSON} not found. Copy it here from ../era-agentic/ first.")
    data = json.load(open(JSON, encoding="utf-8"))
    os.makedirs(OUTDIR, exist_ok=True)

    # flatten to a work list
    jobs = []
    for sym, d in data.items():
        for i, a in enumerate(d.get("announcements", [])):
            url = (a.get("url") or "").strip()
            jobs.append((sym, d.get("company",""), a.get("date","unknown"), a.get("subject","")[:120], url, i))
    total = len(jobs)
    print(f"{len(data)} companies, {total} announcements")

    # resume: which local files already exist
    sess = make_session(); req = 0
    done = ok = nourl = fail = 0
    fcsv = open(MANIFEST, "w", newline="", encoding="utf-8")
    w = csv.writer(fcsv); w.writerow(["symbol","company","date","subject","url","file","status","bytes"])

    for sym, comp, date, subj, url, i in jobs:
        done += 1
        if not url or not url.startswith("http"):
            nourl += 1; w.writerow([sym,comp,date,subj,url,"","no_url",0]); continue
        h = hashlib.md5(url.encode()).hexdigest()[:8]
        fname = f"{sym}_{date}_{h}.pdf"
        fpath = os.path.join(OUTDIR, fname)
        if os.path.exists(fpath) and os.path.getsize(fpath) > 500:
            ok += 1; w.writerow([sym,comp,date,subj,url,fname,"cached",os.path.getsize(fpath)]); continue
        # refresh session occasionally
        req += 1
        if req % 150 == 0:
            sess = make_session()
        try:
            time.sleep(SLEEP)
            r = sess.get(url, timeout=25)
            if r.status_code == 200 and r.content[:4] == b"%PDF":
                open(fpath,"wb").write(r.content)
                ok += 1; w.writerow([sym,comp,date,subj,url,fname,"ok",len(r.content)])
            else:
                fail += 1; w.writerow([sym,comp,date,subj,url,"",f"http_{r.status_code}",0])
        except Exception as e:
            fail += 1; w.writerow([sym,comp,date,subj,url,"",f"err_{str(e)[:25]}",0])
        if done % 100 == 0:
            fcsv.flush(); print(f"  {done}/{total}  ok={ok} cached fail={fail} no_url={nourl}")
    fcsv.close()
    print(f"\nDONE — downloaded/ok={ok}  failed={fail}  no_url={nourl}")
    print(f"PDFs in {OUTDIR}/ , manifest: {MANIFEST}")

if __name__ == "__main__":
    main()
