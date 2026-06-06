"""
NSE Order Bagging Scanner
- Single-threaded, sequential — avoids rate-limit/session issues
- Writes results to order_bagging_results.json after every hit
- Saves progress after every symbol — safe to Ctrl+C and resume
"""

import csv, io, json, sys, time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote as url_quote
import requests

if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

OUTPUT_FILE   = Path(__file__).parent / "order_bagging_results.json"
PROGRESS_FILE = Path(__file__).parent / "order_bagging_progress.json"
LOOKBACK_DAYS = 730
CUTOFF        = datetime.now() - timedelta(days=LOOKBACK_DAYS)

NSE_BASE = "https://www.nseindia.com"
HEADERS  = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

def make_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    try:
        s.get(NSE_BASE, timeout=15)
        time.sleep(1.5)
        s.get(f"{NSE_BASE}/api/marketStatus", timeout=12)
        time.sleep(1.0)
    except Exception as e:
        print(f"  [session warning] {e}")
    return s

def parse_date(s):
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try: return datetime.strptime((s or "").strip()[:11], fmt)
        except: pass
    return None

def get_symbols():
    print("Downloading NSE equity list...")
    s = make_session()
    r = s.get("https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv", timeout=30)
    lines  = r.content.decode("utf-8", errors="replace").splitlines()
    reader = csv.reader(lines)
    next(reader, None)
    symbols = [(row[0].strip(), row[1].strip()) for row in reader if row and row[0].strip()]
    print(f"  {len(symbols)} symbols loaded\n")
    return symbols

def load_progress():
    if PROGRESS_FILE.exists():
        return set(json.load(open(PROGRESS_FILE)))
    return set()

def load_results():
    if OUTPUT_FILE.exists():
        return json.load(open(OUTPUT_FILE, encoding="utf-8"))
    return {}

def save(results, done_set):
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    with open(PROGRESS_FILE, "w") as f:
        json.dump(list(done_set), f)

def check_symbol(session, symbol):
    url = f"{NSE_BASE}/api/corporate-announcements?index=equities&symbol={url_quote(symbol)}"
    try:
        time.sleep(1.0)
        r = session.get(url, timeout=15)
        if r.status_code == 401:
            return None, True   # session expired
        if r.status_code != 200:
            return [], False
        rows = r.json()
        if isinstance(rows, dict):
            rows = rows.get("data", [])
        hits = []
        for row in (rows if isinstance(rows, list) else []):
            text = " ".join(str(row.get(k,"")) for k in ("desc","subject","attchmntText","headline"))
            if "bagging" not in text.lower():
                continue
            d = parse_date(row.get("an_dt") or row.get("sort_date",""))
            if d and d < CUTOFF:
                continue
            att = row.get("attchmntFile","") or ""
            if att and not att.startswith("http"):
                att = NSE_BASE + ("" if att.startswith("/") else "/") + att
            hits.append({
                "date":    d.strftime("%Y-%m-%d") if d else "unknown",
                "subject": text[:120].strip(),
                "url":     att,
            })
        return hits, False
    except Exception as e:
        print(f"  [error] {symbol}: {e}")
        return [], False

def main():
    symbols  = get_symbols()
    done_set = load_progress()
    results  = load_results()
    total    = len(symbols)
    session  = make_session()
    req_count = 0

    if done_set:
        print(f"Resuming — {len(done_set)} already done, {len(results)} hits so far\n")

    print(f"{'='*65}")
    print(f" Scanning {total} symbols  |  lookback {LOOKBACK_DAYS} days")
    print(f"{'='*65}\n")

    for i, (symbol, company) in enumerate(symbols, 1):
        if symbol in done_set:
            continue

        # Refresh session every 100 requests
        req_count += 1
        if req_count % 100 == 0:
            print("  [refreshing NSE session...]")
            session = make_session()

        hits, expired = check_symbol(session, symbol)

        if expired:
            print("  [session expired — refreshing...]")
            session = make_session()
            hits, _ = check_symbol(session, symbol)

        done_set.add(symbol)

        pct = i * 100 // total
        if hits:
            results[symbol] = {"company": company, "count": len(hits), "announcements": hits}
            print(f"[{i:4d}/{total}  {pct:3d}%]  {symbol:20s}  HIT  {len(hits)} announcements  (total hits: {len(results)})")
        else:
            print(f"[{i:4d}/{total}  {pct:3d}%]  {symbol:20s}  -")

        # Save after every symbol
        save(results, done_set)

    print(f"\n{'='*65}")
    print(f"DONE — {len(results)} companies with order bagging announcements")
    print(f"Results: {OUTPUT_FILE}")
    print(f"\nTop companies by announcement count:")
    for sym, d in sorted(results.items(), key=lambda x: -x[1]["count"])[:20]:
        print(f"  {sym:20s}  {d['company'][:40]:40s}  {d['count']} announcements")

if __name__ == "__main__":
    main()
