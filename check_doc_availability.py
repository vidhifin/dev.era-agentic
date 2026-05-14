"""
check_doc_availability.py
=========================
Samples companies from india_market.duckdb and checks which document
types are actually available on NSE for each — without downloading any PDFs.

Usage:
    python3 check_doc_availability.py              # sample 200 companies (~30-40 min)
    python3 check_doc_availability.py --all        # all 2374 companies (~4-5 hrs)
    python3 check_doc_availability.py --n 50       # quick test with 50 companies
    python3 check_doc_availability.py --nifty 50   # all Nifty 50 companies (~8 min)
    python3 check_doc_availability.py --nifty 500  # all Nifty 500 companies (~80 min)

Output:
    doc_availability_results.csv   — one row per company
    doc_availability_summary.txt   — human-readable report

Reuses the session/fetch helpers from era-server/nse_ingest_route.py.
"""

import argparse
import csv
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from threading import Lock

import duckdb
import requests

# ── Config ────────────────────────────────────────────────────────────────────
DB_PATH      = os.path.join(os.path.dirname(__file__), "..", "india_market.duckdb")
OUT_CSV      = os.path.join(os.path.dirname(__file__), "doc_availability_results.csv")
OUT_SUMMARY  = os.path.join(os.path.dirname(__file__), "doc_availability_summary.txt")
NSE_BASE     = "https://www.nseindia.com"
MAX_WORKERS  = 5        # concurrent NSE API threads — don't push above 8 or you'll get blocked
PAUSE_SECS   = 0.5      # between API calls within a worker
SESSION_TTL  = 200      # seconds before refreshing NSE session per worker

NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept":          "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer":         "https://www.nseindia.com/",
    "Connection":      "keep-alive",
}

CONCALL_KEYWORDS = [
    "concall", "con call", "conference call", "earnings call",
    "earnings conference", "transcript", "analysts call", "analyst call",
    "investors call", "investor call", "post result", "post-result",
    "q1 call", "q2 call", "q3 call", "q4 call",
    # Indian NSE filing subject patterns
    "audio recording", "audio transcript", "proceedings of",
    "analyst meet", "analyst conference", "investor meet",
    "copy of presentation", "copy of transcript",
    "outcome of analyst", "outcome of investor",
    "earning call", "earning conference",
]

print_lock = Lock()

def log(msg):
    with print_lock:
        print(msg, flush=True)


# ── NSE Session (one per worker thread) ──────────────────────────────────────

def make_nse_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(NSE_HEADERS)
    try:
        session.get(NSE_BASE, timeout=15)
        time.sleep(0.8)
        session.get(f"{NSE_BASE}/api/marketStatus", timeout=12)
        time.sleep(0.4)
    except Exception:
        pass
    return session


# ── NSE API calls (check-only — no PDF download) ─────────────────────────────

def check_annual_reports(session, symbol) -> int:
    """
    Returns count of annual report PDFs for FY2024 and FY2025 only.
    Confirmed field from debug: 'toYr' holds the ending year (e.g. 2025 for FY2025).
    Only counts records where toYr >= 2024 AND a PDF link exists.
    """
    url = f"{NSE_BASE}/api/annual-reports?index=equities&symbol={symbol}"
    try:
        r = session.get(url, timeout=15)
        if r.status_code != 200:
            return -1
        data = r.json()
        items = data.get("data", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        pdf_items = []
        for x in items:
            # Only FY2024 (toYr=2024) and FY2025 (toYr=2025)
            try:
                to_yr = int(x.get("toYr", 0))
            except (ValueError, TypeError):
                to_yr = 0
            if to_yr < 2024:
                continue
            if _record_has_pdf(x):
                pdf_items.append(x)
        return len(pdf_items)
    except Exception:
        return -1


def _record_has_pdf(record: dict) -> bool:
    """
    Scan ALL string fields in an NSE API record for anything that looks like
    a PDF link. NSE field names vary wildly across endpoints and change over
    time — scanning every value is the only reliable approach.
    Excludes pure XBRL/ZIP files that have no accompanying PDF.
    """
    for val in record.values():
        if not isinstance(val, str) or not val.strip():
            continue
        v = val.strip().lower()
        # Direct .pdf extension (relative path like "/xyz/report.pdf" or filename "report.pdf")
        if v.endswith(".pdf"):
            return True
        # Full URL containing .pdf
        if v.startswith("http") and ".pdf" in v:
            return True
    return False


def check_quarterly_results(session, symbol) -> tuple[int, int]:
    """
    Returns (xbrl_count, pdf_count) for quarterly results — last 2 years only.

    NSE confirmed: quarterly results are XBRL-only (no PDF). We filter to
    quarters where toDate falls within the last 2 years (May 2024 – May 2026),
    giving us a maximum of 8 quarters (FY2024 Q1–Q4 + FY2025 Q1–Q4 or similar).

    Confirmed date field from debug: 'toDate' in format '31-Dec-2024'.
    """
    url = (
        f"{NSE_BASE}/api/corporates-financial-results"
        f"?index=equities&period=Quarterly&symbol={symbol}"
    )
    cutoff = datetime.now() - timedelta(days=730)  # 2 years back

    try:
        r = session.get(url, timeout=15)
        if r.status_code != 200:
            return -1, -1
        data = r.json()
        items = (
            data.get("data", data.get("results", []))
            if isinstance(data, dict)
            else (data if isinstance(data, list) else [])
        )

        xbrl_count = 0
        pdf_count  = 0
        for x in items:
            # Date filter — only last 2 years
            to_date_str = x.get("toDate", "") or x.get("fromDate", "")
            if to_date_str:
                try:
                    # Format confirmed from debug: '31-Dec-2024'
                    rec_date = datetime.strptime(to_date_str.strip(), "%d-%b-%Y")
                except ValueError:
                    try:
                        rec_date = datetime.strptime(to_date_str.strip()[:10], "%Y-%m-%d")
                    except ValueError:
                        rec_date = datetime.now()  # unknown — include it
                if rec_date < cutoff:
                    continue  # older than 2 years — skip

            xbrl_val = str(x.get("xbrl", "") or "").strip().lower()
            if xbrl_val.endswith((".xml", ".xbrl")) or "xbrl" in xbrl_val:
                xbrl_count += 1
            if _record_has_pdf(x):
                pdf_count += 1

        return xbrl_count, pdf_count
    except Exception:
        return -1, -1


def _ann_text(row: dict) -> str:
    """
    Extract all searchable text from an NSE announcement record.
    Confirmed fields from debug: 'desc' is the subject line, 'attchmntText'
    is a longer description. Both need to be searched for keyword matching.
    """
    return (
        row.get("desc", "") + " " +
        row.get("attchmntText", "") + " " +
        row.get("subject", "") + " " +
        row.get("headline", "")
    ).lower()


def _ann_has_pdf(row: dict) -> bool:
    """
    Check if an NSE announcement has a PDF attachment.
    Confirmed field from debug: 'attchmntFile' holds the full PDF URL.
    """
    att = row.get("attchmntFile", "")
    if isinstance(att, str) and att.strip():
        v = att.strip().lower()
        if v.endswith(".pdf") or (v.startswith("http") and ".pdf" in v):
            return True
    return _record_has_pdf(row)  # fallback: scan all fields


def check_announcements(session, symbol, keywords, lookback_days=450) -> int:
    """
    Returns count of announcements matching keywords that also have a PDF.
    Uses 'attchmntFile' (confirmed field) for PDF check and 'desc'/'attchmntText'
    for keyword matching.
    No date filter — NSE sometimes returns empty arrays with date params.
    We filter by date client-side instead.
    """
    url = f"{NSE_BASE}/api/corporate-announcements?index=equities&symbol={symbol}"
    cutoff = datetime.now() - timedelta(days=lookback_days)

    try:
        r = session.get(url, timeout=15)
        if r.status_code != 200:
            return -1
        data = r.json()
        rows = data if isinstance(data, list) else data.get("data", [])

        matched = []
        for row in rows:
            # Client-side date filter using 'an_dt' field (e.g. "13-May-2026 17:05:36")
            an_dt_str = row.get("an_dt", "") or row.get("sort_date", "")
            if an_dt_str:
                try:
                    # Try "DD-Mon-YYYY HH:MM:SS" format first
                    ann_date = datetime.strptime(an_dt_str[:11].strip(), "%d-%b-%Y")
                except ValueError:
                    try:
                        ann_date = datetime.strptime(an_dt_str[:10].strip(), "%Y-%m-%d")
                    except ValueError:
                        ann_date = datetime.now()  # unknown date — include it
                if ann_date < cutoff:
                    continue  # too old

            text = _ann_text(row)
            has_kw  = any(kw in text for kw in keywords)
            has_pdf = _ann_has_pdf(row)
            if has_kw and has_pdf:
                matched.append(row)

        return len(matched)
    except Exception:
        return -1


def check_corporate_announcements_all(session, symbol, lookback_days=730, max_docs=5) -> int:
    """
    Returns count of the N most recent corporate announcement PDFs in last 2 years.
    Capped at max_docs (default 5) — we only ingest the latest few per company.
    NSE returns announcements newest-first, so we just take the first max_docs with PDFs.
    Uses confirmed field 'attchmntFile' for PDF detection.
    No server-side date filter — filters client-side on 'an_dt'.
    """
    url = f"{NSE_BASE}/api/corporate-announcements?index=equities&symbol={symbol}"
    cutoff = datetime.now() - timedelta(days=lookback_days)

    try:
        r = session.get(url, timeout=15)
        if r.status_code != 200:
            return -1
        data = r.json()
        rows = data if isinstance(data, list) else data.get("data", [])

        count = 0
        for row in rows:
            if count >= max_docs:
                break
            an_dt_str = row.get("an_dt", "") or row.get("sort_date", "")
            if an_dt_str:
                try:
                    ann_date = datetime.strptime(an_dt_str[:11].strip(), "%d-%b-%Y")
                except ValueError:
                    try:
                        ann_date = datetime.strptime(an_dt_str[:10].strip(), "%Y-%m-%d")
                    except ValueError:
                        ann_date = datetime.now()
                if ann_date < cutoff:
                    continue
            if _ann_has_pdf(row):
                count += 1
        return count
    except Exception:
        return -1


# ── Per-company check ─────────────────────────────────────────────────────────

def check_company(args):
    """
    Runs all document availability checks for one company.
    Returns a result dict.
    """
    symbol, company_name, sector, tier, session_holder = args

    # Refresh session if needed
    session = session_holder["session"]
    if time.time() - session_holder["created_at"] > SESSION_TTL:
        try:
            session_holder["session"] = make_nse_session()
            session_holder["created_at"] = time.time()
            session = session_holder["session"]
        except Exception:
            pass

    result = {
        "symbol":           symbol,
        "company_name":     company_name,
        "sector":           sector,
        "tier":             tier,
        "annual_reports":   0,   # PDF count from NSE annual-reports API
        "quarterly_xbrl":   0,   # XBRL (XML) quarterly filings — no PDF on NSE
        "quarterly_pdf":    0,   # PDF quarterly filings — almost always 0 on NSE
        "concall_pdf":      0,   # Concall transcript PDFs in NSE announcements
        "corp_ann_pdf":     0,   # 5 most recent announcement PDFs (last 2yr)
        "api_errors":       0,
        "checked_at":       datetime.now().isoformat(),
    }

    try:
        # Annual reports
        n = check_annual_reports(session, symbol)
        if n < 0:
            result["api_errors"] += 1
        else:
            result["annual_reports"] = n
        time.sleep(PAUSE_SECS)

        # Quarterly results — returns (xbrl_count, pdf_count)
        xbrl_n, pdf_n = check_quarterly_results(session, symbol)
        if xbrl_n < 0:
            result["api_errors"] += 1
        else:
            result["quarterly_xbrl"] = xbrl_n
            result["quarterly_pdf"]  = pdf_n
        time.sleep(PAUSE_SECS)

        # Concall transcripts (last 2 years, must have PDF)
        n = check_announcements(session, symbol, CONCALL_KEYWORDS, lookback_days=730)
        if n < 0:
            result["api_errors"] += 1
        else:
            result["concall_pdf"] = n
        time.sleep(PAUSE_SECS)

        # 5 most recent corporate announcement PDFs (last 2 years)
        n = check_corporate_announcements_all(session, symbol, lookback_days=730, max_docs=5)
        if n < 0:
            result["api_errors"] += 1
        else:
            result["corp_ann_pdf"] = n

    except Exception as e:
        result["api_errors"] = 5
        log(f"  [ERROR] {symbol}: {e}")

    return result


# ── Nifty index helpers ───────────────────────────────────────────────────────

NIFTY_INDEX_MAP = {
    50:  "NIFTY 50",
    100: "NIFTY 100",
    200: "NIFTY 200",
    500: "NIFTY 500",
}

def fetch_nifty_symbols(n: int) -> set[str]:
    """
    Fetch the list of symbols in the Nifty N index directly from NSE.
    Returns a set of symbol strings (e.g. {'RELIANCE', 'INFY', ...}).
    n must be one of 50, 100, 200, 500.
    """
    import urllib.parse
    index_name = NIFTY_INDEX_MAP.get(n, "NIFTY 500")
    session = make_nse_session()
    url = f"{NSE_BASE}/api/equity-stockIndices?index={urllib.parse.quote(index_name)}"
    print(f"Fetching {index_name} constituents from NSE...")
    try:
        r = session.get(url, timeout=20)
        r.raise_for_status()
        data = r.json()
        items = data.get("data", [])
        symbols = {item["symbol"] for item in items if "symbol" in item}
        # NSE includes a "__ALL__" meta row — drop it
        symbols.discard("__ALL__")
        print(f"  → {len(symbols)} symbols fetched from {index_name}")
        return symbols
    except Exception as e:
        print(f"  WARNING: Could not fetch {index_name} from NSE: {e}")
        print("  Falling back to top-N companies by revenue from DB.")
        return set()


# ── Load companies from DuckDB ────────────────────────────────────────────────

def load_companies(db_path: str) -> list[dict]:
    conn = duckdb.connect(os.path.abspath(db_path), read_only=True)
    rows = conn.execute("""
        WITH fin_latest AS (
            SELECT f.symbol, f.revenue
            FROM financials f
            INNER JOIN (
                SELECT symbol, MAX(year) AS max_year
                FROM financials WHERE quarter = 0
                GROUP BY symbol
            ) ly ON f.symbol = ly.symbol AND f.year = ly.max_year
            WHERE f.quarter = 0
        )
        SELECT c.symbol, c.company_name, COALESCE(c.sector, 'Unknown') AS sector,
               COALESCE(fl.revenue, 0) AS revenue,
               CASE
                   WHEN fl.revenue >= 50000 THEN 'large'
                   WHEN fl.revenue >= 5000  THEN 'mid'
                   WHEN fl.revenue >= 500   THEN 'small'
                   ELSE 'micro'
               END AS tier
        FROM companies c
        LEFT JOIN fin_latest fl ON c.symbol = fl.symbol
        ORDER BY fl.revenue DESC NULLS LAST
    """).fetchall()
    conn.close()

    return [
        {"symbol": r[0], "company_name": r[1], "sector": r[2],
         "revenue": r[3], "tier": r[4]}
        for r in rows
    ]


def stratified_sample(companies: list[dict], n: int) -> list[dict]:
    """Take a proportional stratified sample across tiers."""
    tiers = {"large": [], "mid": [], "small": [], "micro": []}
    for c in companies:
        tiers[c["tier"]].append(c)

    total = len(companies)
    sampled = []
    for tier, tier_cos in tiers.items():
        k = max(1, round(n * len(tier_cos) / total))
        k = min(k, len(tier_cos))
        sampled.extend(random.sample(tier_cos, k))

    # Trim to exactly n if over
    random.shuffle(sampled)
    return sampled[:n]


# ── Summary report ────────────────────────────────────────────────────────────

def print_and_save_summary(results: list[dict], sample_size: int, total_companies: int):
    lines = []

    def add(line=""):
        lines.append(line)
        print(line)

    add("=" * 65)
    add("  NSE DOCUMENT AVAILABILITY REPORT")
    add(f"  Sampled {sample_size} of {total_companies} companies")
    add(f"  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    add("=" * 65)

    # Overall stats
    has_ar     = [r for r in results if r["annual_reports"] > 0]
    has_xbrl   = [r for r in results if r["quarterly_xbrl"] > 0]
    has_qr_pdf = [r for r in results if r["quarterly_pdf"] > 0]
    has_cc     = [r for r in results if r["concall_pdf"] > 0]
    has_corp   = [r for r in results if r["corp_ann_pdf"] > 0]
    errors     = [r for r in results if r["api_errors"] >= 4]

    pct = lambda n: f"{n}/{sample_size} ({100*n//sample_size}%)"
    add()
    add("OVERALL (all tiers):")
    add(f"  Annual report PDFs (FY24+FY25):  {pct(len(has_ar))}")
    add(f"  Quarterly results XBRL (2yr):    {pct(len(has_xbrl))}  ← 8 quarters, structured XML only")
    add(f"  Quarterly results PDF (2yr):     {pct(len(has_qr_pdf))}  ← expected ~0, NSE is XBRL-only")
    add(f"  Concall transcripts (2yr):       {pct(len(has_cc))}  ← PDF filed on NSE")
    add(f"  Corp announcements (top 5, 2yr): {pct(len(has_corp))}")
    add(f"  API errors / blocked:            {pct(len(errors))}")

    # Per-tier breakdown
    tiers = ["large", "mid", "small", "micro"]
    for tier in tiers:
        tier_res = [r for r in results if r["tier"] == tier]
        if not tier_res:
            continue
        n = len(tier_res)
        add()
        add(f"TIER: {tier.upper()} ({n} companies sampled)")
        t_pct = lambda x: f"{x}/{n} ({100*x//n if n else 0}%)"
        add(f"  Annual report PDFs:       {t_pct(sum(1 for r in tier_res if r['annual_reports']>0))}")
        add(f"  Quarterly XBRL (XML):     {t_pct(sum(1 for r in tier_res if r['quarterly_xbrl']>0))}")
        add(f"  Quarterly PDFs:           {t_pct(sum(1 for r in tier_res if r['quarterly_pdf']>0))}")
        add(f"  Concall PDFs (NSE):       {t_pct(sum(1 for r in tier_res if r['concall_pdf']>0))}")
        add(f"  Corp anns (top 5, 2yr):   {t_pct(sum(1 for r in tier_res if r['corp_ann_pdf']>0))}")
        avg_xbrl = sum(r["quarterly_xbrl"] for r in tier_res) / n
        avg_cc   = sum(r["concall_pdf"]    for r in tier_res) / n
        avg_ann  = sum(r["corp_ann_pdf"]   for r in tier_res) / n
        add(f"  Avg XBRL filings/co:      {avg_xbrl:.1f}")
        add(f"  Avg concall PDFs/co:      {avg_cc:.1f}")
        add(f"  Avg corp ann PDFs/co:     {avg_ann:.1f}  (capped at 5)")

    # Extrapolate to full universe
    is_full_sample = (sample_size == total_companies)
    add()
    add("=" * 65)
    if is_full_sample:
        add(f"RESULTS (FULL {total_companies:,} COMPANIES):")
    else:
        add(f"EXTRAPOLATED TO FULL {total_companies:,} COMPANIES:")
    add("=" * 65)
    ar_pct   = len(has_ar)   / sample_size
    xbrl_pct = len(has_xbrl) / sample_size
    cc_pct   = len(has_cc)   / sample_size
    ca_pct   = len(has_corp) / sample_size

    avg_ar   = sum(r["annual_reports"] for r in has_ar)   / len(has_ar)   if has_ar   else 0
    avg_xbrl = sum(r["quarterly_xbrl"] for r in has_xbrl) / len(has_xbrl) if has_xbrl else 0
    avg_cc   = sum(r["concall_pdf"]    for r in has_cc)   / len(has_cc)   if has_cc   else 0
    avg_ann  = sum(r["corp_ann_pdf"]   for r in has_corp) / len(has_corp) if has_corp else 0

    total = total_companies
    est_ar_cos   = round(ar_pct   * total)
    est_xbrl_cos = round(xbrl_pct * total)
    est_cc_cos   = round(cc_pct   * total)
    est_ann_cos  = round(ca_pct   * total)

    est_ar_docs   = round(est_ar_cos   * avg_ar)
    est_xbrl_docs = round(est_xbrl_cos * avg_xbrl)
    est_cc_docs   = round(est_cc_cos   * avg_cc)
    est_ann_docs  = round(est_ann_cos  * avg_ann)
    est_total_pdf = est_ar_docs + est_cc_docs + est_ann_docs

    add(f"  Annual report PDFs    — {est_ar_cos:,} cos, ~{est_ar_docs:,} PDFs (RAG ✅)")
    add(f"  Quarterly XBRL        — {est_xbrl_cos:,} cos, ~{est_xbrl_docs:,} files (structured data, not RAG)")
    add(f"  Concall transcripts   — {est_cc_cos:,} cos, ~{est_cc_docs:,} PDFs (RAG ✅, NSE-filed only)")
    add(f"  Corp anns (top 5/co)  — {est_ann_cos:,} cos, ~{est_ann_docs:,} PDFs (RAG ✅)")
    add(f"  ─────────────────────────────────────────────")
    add(f"  TOTAL RAG-ready PDFs  — ~{est_total_pdf:,}")
    add()
    embed_cost = est_total_pdf * 0.0004   # ~2K tokens/PDF avg, $0.02/1M tok
    add(f"  Embedding cost (512-dim, $0.02/1M tok): ~${embed_cost:.0f}")
    add(f"  + Haiku on-demand chat budget:          ~$50")
    add(f"  TOTAL estimated cost:                   ~${embed_cost + 50:.0f}")
    add("=" * 65)

    with open(OUT_SUMMARY, "w") as f:
        f.write("\n".join(lines))
    print(f"\nSummary saved → {OUT_SUMMARY}")


# ── Main ──────────────────────────────────────────────────────────────────────

def debug_symbol(symbol: str):
    """Dump raw NSE API responses for one symbol so you can see field names."""
    import json
    print(f"\n{'='*60}")
    print(f"DEBUG MODE — raw NSE API responses for {symbol}")
    print(f"{'='*60}\n")

    session = make_nse_session()

    endpoints = [
        ("Annual reports",
         f"{NSE_BASE}/api/annual-reports?index=equities&symbol={symbol}"),
        ("Quarterly results",
         f"{NSE_BASE}/api/corporates-financial-results?index=equities&period=Quarterly&symbol={symbol}"),
        ("Corp announcements (no date filter)",
         f"{NSE_BASE}/api/corporate-announcements?index=equities&symbol={symbol}"),
    ]

    for label, url in endpoints:
        print(f"\n── {label} ──")
        print(f"   URL: {url}")
        try:
            r = session.get(url, timeout=15)
            print(f"   Status: {r.status_code}")
            if r.status_code == 200:
                data = r.json()
                items = (
                    data.get("data", data.get("results", []))
                    if isinstance(data, dict)
                    else (data if isinstance(data, list) else [])
                )
                print(f"   Records returned: {len(items)}")
                if items:
                    print(f"   First record fields: {list(items[0].keys())}")
                    print(f"   First record (truncated):")
                    # Print each field value (truncated to 120 chars)
                    for k, v in items[0].items():
                        sv = str(v)[:120]
                        print(f"     {k}: {sv}")
                else:
                    print(f"   Raw response: {json.dumps(data)[:500]}")
        except Exception as e:
            print(f"   ERROR: {e}")
        time.sleep(1)

    print(f"\n{'='*60}\n")


def main():
    parser = argparse.ArgumentParser(description="Check NSE document availability")
    parser.add_argument("--all",   action="store_true", help="Check all companies (slow)")
    parser.add_argument("--n",     type=int, default=200, help="Sample size (default 200)")
    parser.add_argument("--seed",  type=int, default=42,  help="Random seed for reproducibility")
    parser.add_argument("--nifty", type=int, default=None, choices=[50, 100, 200, 500],
                        help="Restrict to Nifty N index companies (50/100/200/500). Checks ALL of them.")
    parser.add_argument("--debug", type=str, default=None,
                        help="Dump raw NSE API responses for one symbol, e.g. --debug HDFCBANK")
    args = parser.parse_args()

    # Debug mode — dump raw responses and exit
    if args.debug:
        debug_symbol(args.debug.strip().upper())
        return

    random.seed(args.seed)

    db_path = os.path.abspath(DB_PATH)
    if not os.path.exists(db_path):
        print(f"ERROR: DB not found at {db_path}")
        print("Edit DB_PATH at top of script to point to your india_market.duckdb")
        sys.exit(1)

    print(f"Loading companies from {db_path}...")
    companies = load_companies(db_path)
    print(f"  {len(companies)} companies loaded")

    # ── Nifty filter ──────────────────────────────────────────────────────────
    if args.nifty:
        nifty_syms = fetch_nifty_symbols(args.nifty)
        if nifty_syms:
            companies = [c for c in companies if c["symbol"] in nifty_syms]
            # If some Nifty symbols aren't in our DB, log them
            db_syms = {c["symbol"] for c in companies}
            missing = nifty_syms - db_syms
            if missing:
                print(f"  Note: {len(missing)} Nifty symbols not in DB (delisted/new): "
                      f"{', '.join(sorted(missing)[:10])}{'...' if len(missing)>10 else ''}")
        else:
            # Fallback: top N companies by revenue
            print(f"  Falling back to top-{args.nifty} companies by revenue.")
            companies = companies[:args.nifty]
        print(f"  Nifty {args.nifty} universe: {len(companies)} companies to check")
        sample = companies   # Check ALL Nifty companies (not a sub-sample)
    elif args.all:
        sample = companies
    else:
        sample = stratified_sample(companies, args.n)

    n = len(sample)
    tier_counts = {}
    for c in sample:
        tier_counts[c["tier"]] = tier_counts.get(c["tier"], 0) + 1
    print(f"\nSampling {n} companies:")
    for t in ["large", "mid", "small", "micro"]:
        print(f"  {t}: {tier_counts.get(t, 0)}")

    est_minutes = n * 4 * PAUSE_SECS / MAX_WORKERS / 60 + n * 0.3 / MAX_WORKERS
    print(f"\nEstimated time: ~{est_minutes:.0f}–{est_minutes*2:.0f} minutes with {MAX_WORKERS} workers")
    print(f"Results → {OUT_CSV}")
    print("─" * 50)

    # Build per-worker session holders (each thread gets its own session)
    session_holders = [
        {"session": make_nse_session(), "created_at": time.time()}
        for _ in range(MAX_WORKERS)
    ]

    results = []
    done    = 0
    start   = time.time()

    # Assign session holders round-robin to tasks
    task_args = [
        (c["symbol"], c["company_name"], c["sector"], c["tier"],
         session_holders[i % MAX_WORKERS])
        for i, c in enumerate(sample)
    ]

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(check_company, arg): arg for arg in task_args}
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            done += 1
            elapsed = time.time() - start
            rate    = done / elapsed * 60
            eta     = (n - done) / (rate / 60) if rate > 0 else 0
            log(
                f"[{done:>4}/{n}] {result['symbol']:<15} "
                f"AR={result['annual_reports']} "
                f"XBRL={result['quarterly_xbrl']} QR_PDF={result['quarterly_pdf']} "
                f"CC={result['concall_pdf']} "
                f"ANN={result['corp_ann_pdf']}"
                + (f"  ⚠ errors" if result['api_errors'] >= 4 else "")
                + f"  | ETA {eta/60:.1f}m"
            )

    # Write CSV
    fieldnames = [
        "symbol", "company_name", "sector", "tier",
        "annual_reports", "quarterly_xbrl", "quarterly_pdf",
        "concall_pdf", "corp_ann_pdf", "api_errors", "checked_at"
    ]
    with open(OUT_CSV, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)
    print(f"\nDetailed results saved → {OUT_CSV}")

    # Print summary
    print()
    print_and_save_summary(results, n, len(companies))


if __name__ == "__main__":
    main()
