"""
NSE Auto-Ingest Route
=====================
FastAPI router that fetches NSE documents for a symbol, ingests them into
FinRptAnalyser, and extracts structured forward guidance into DuckDB.

Steps per symbol (all run in background):
  1. Annual report     — latest from NSE annual-reports API
  2. Quarterly results — latest from NSE financial-results API
  3. Investor PPT      — latest investor presentation / analyst meet
  4. Concall transcript— latest earnings call transcript from NSE announcements
  5. Guidance extract  — Claude reads concall text → structured guidance → DuckDB

Endpoints:
  GET  /api/auto-ingest?symbol=HDFCBANK
  GET  /api/auto-ingest/status?job_id=<id>

Fiscal year convention (India): April → March
  April 2026 – March 2027 = FY2027
  _current_fy_int()           → 2027  (in April 2026)
  _current_quarter_label()    → "Q1FY27"
  _last_completed_quarter()   → "Q4FY26"
"""

import asyncio
import base64
import io
import json
import os
import re
import time
import uuid
from datetime import datetime, timedelta
from typing import Optional

import requests
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from fastapi.responses import JSONResponse

router = APIRouter(tags=["nse-ingest"])

# ── In-memory job tracker ─────────────────────────────────────────────────────
_JOBS: dict[str, dict] = {}

# ── Config ────────────────────────────────────────────────────────────────────
FINRPT_BASE     = "http://localhost:3000"
INGEST_ENDPOINT = f"{FINRPT_BASE}/api/promise-tracker/ingest"
NSE_BASE        = "https://www.nseindia.com"
ARCHIVES_BASE   = "https://nsearchives.nseindia.com"

NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept":          "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9,hi;q=0.8",
    # NOT 'br': requests can't decode brotli without the brotli package → NSE's
    # br-compressed JSON would arrive as raw bytes and fail to parse. gzip/deflate only.
    "Accept-Encoding": "gzip, deflate",
    "Referer":         "https://www.nseindia.com/",
    "Connection":      "keep-alive",
}

PDF_HEADERS = {
    "User-Agent": NSE_HEADERS["User-Agent"],
    "Accept":     "application/pdf,*/*",
    "Referer":    "https://www.nseindia.com/",
}

# ── Concall subject keywords (NSE announcement subject field) ─────────────────
# These match the subject strings NSE-listed companies use when filing transcripts.
CONCALL_KEYWORDS = [
    "concall",
    "con call",
    "conference call",
    "earnings call",
    "earnings conference",
    "transcript",
    "analysts call",
    "analyst call",
    "investors call",
    "investor call",
    "post result",
    "post-result",
    "q1 call", "q2 call", "q3 call", "q4 call",
]

# ── Guidance metrics Claude should extract ────────────────────────────────────
GUIDANCE_METRICS = [
    "revenue_growth", "sales_growth",
    "loan_book_growth", "deposit_growth", "aum_growth",
    "net_interest_margin", "nim",
    "ebitda_margin", "pat_margin",
    "volume_growth", "volume_target",
    "capex", "capex_guidance",
    "roe_target", "roa_target",
    "credit_cost", "npa_target", "gnpa_target",
    "dividend_payout",
    "headcount_growth", "hiring_target",
    "store_expansion", "outlet_target",
    "price_increase", "price_hike",
    "debt_reduction", "leverage_target",
    "other",
]


# ══════════════════════════════════════════════════════════════════════════════
#  FISCAL YEAR / QUARTER HELPERS  (auto-advance — no hardcoded years)
# ══════════════════════════════════════════════════════════════════════════════

def _current_fy_int() -> int:
    """
    Indian fiscal year that is currently in progress.
    April 2026 → March 2027 = FY2027  → returns 2027
    January 2027 → March 2027         → returns 2027
    """
    now = datetime.now()
    return now.year + 1 if now.month >= 4 else now.year


def _current_quarter_label() -> str:
    """
    Current quarter label, e.g. 'Q1FY27' in April–June 2026.
    Indian FY quarters: Q1=Apr-Jun, Q2=Jul-Sep, Q3=Oct-Dec, Q4=Jan-Mar
    """
    now = datetime.now()
    m   = now.month
    if m in (4, 5, 6):
        q, fy = 1, now.year + 1
    elif m in (7, 8, 9):
        q, fy = 2, now.year + 1
    elif m in (10, 11, 12):
        q, fy = 3, now.year + 1
    else:                         # Jan-Mar
        q, fy = 4, now.year
    return f"Q{q}FY{str(fy)[2:]}"


def _last_completed_quarter() -> str:
    """
    Most recently completed quarter, e.g. 'Q4FY26' in April 2026.
    (one quarter behind _current_quarter_label)
    """
    now = datetime.now()
    m   = now.month
    if m in (4, 5, 6):          # current = Q1FY(y+1) → last = Q4FY(y)
        q, fy = 4, now.year
    elif m in (7, 8, 9):        # current = Q2 → last = Q1
        q, fy = 1, now.year + 1
    elif m in (10, 11, 12):     # current = Q3 → last = Q2
        q, fy = 2, now.year + 1
    else:                       # Jan-Mar: current = Q4 → last = Q3
        q, fy = 3, now.year
    return f"Q{q}FY{str(fy)[2:]}"


def _fy_label(year_int: int) -> str:
    """2027 → 'FY27'"""
    return f"FY{str(year_int)[2:]}"


# ══════════════════════════════════════════════════════════════════════════════
#  NSE SESSION
# ══════════════════════════════════════════════════════════════════════════════

def _get_nse_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(NSE_HEADERS)
    try:
        session.get(NSE_BASE, timeout=15)
        time.sleep(0.8)
        session.get(
            f"{NSE_BASE}/companies-listing/corporate-filings-annual-reports",
            timeout=15,
        )
        time.sleep(0.5)
    except Exception:
        pass
    return session


# ══════════════════════════════════════════════════════════════════════════════
#  NSE FETCH HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _fetch_annual_reports(session: requests.Session, symbol: str) -> list[dict]:
    url = f"{NSE_BASE}/api/annual-reports?index=equities&symbol={symbol}"
    try:
        r = session.get(url, timeout=15)
        if r.status_code != 200:
            return []
        data = r.json()
        return data.get("data", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    except Exception:
        return []


def _fetch_quarterly_results(session: requests.Session, symbol: str) -> list[dict]:
    url = (
        f"{NSE_BASE}/api/corporates-financial-results"
        f"?index=equities&period=Quarterly&symbol={symbol}"
    )
    try:
        r = session.get(url, timeout=15)
        if r.status_code != 200:
            return []
        data = r.json()
        return data.get("data", data.get("results", [])) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    except Exception:
        return []


def _fetch_announcements(
    session: requests.Session,
    symbol: str,
    keywords: list[str],
    lookback_days: int = 450,   # ~15 months — captures last 4 quarters comfortably
) -> list[dict]:
    """
    Generic NSE corporate-announcements fetcher filtered by subject keywords.
    lookback_days auto-advances: always relative to today, never hardcoded.
    """
    to_dt   = datetime.now()
    from_dt = to_dt - timedelta(days=lookback_days)
    url = (
        f"{NSE_BASE}/api/corporate-announcements"
        f"?index=equities&symbol={symbol}"
        f"&from_date={from_dt.strftime('%d-%m-%Y')}"
        f"&to_date={to_dt.strftime('%d-%m-%Y')}"
    )
    try:
        r = session.get(url, timeout=15)
        if r.status_code != 200:
            return []
        data = r.json()
        rows = data if isinstance(data, list) else data.get("data", [])
        return [
            row for row in rows
            if any(
                kw in (row.get("subject", "") + " " + row.get("desc", "")).lower()
                for kw in keywords
            )
        ]
    except Exception:
        return []


def _fetch_investor_ppts(session: requests.Session, symbol: str) -> list[dict]:
    return _fetch_announcements(session, symbol, keywords=[
        "investor presentation", "analyst meet", "investor day",
        "earnings presentation", "results presentation",
    ])


def _fetch_concall_transcripts(session: requests.Session, symbol: str) -> list[dict]:
    """
    Fetch the latest concall transcript filings from NSE.
    Returns all matches sorted newest-first; caller takes [0] for the latest.
    """
    return _fetch_announcements(session, symbol, keywords=CONCALL_KEYWORDS)


# ══════════════════════════════════════════════════════════════════════════════
#  PDF URL + TEXT EXTRACTION
# ══════════════════════════════════════════════════════════════════════════════

def _normalise_url(raw: str) -> Optional[str]:
    raw = raw.strip()
    if not raw or raw.lower() in ("null", "none", "na", "-"):
        return None
    if raw.startswith("http"):
        return raw
    if raw.startswith("/"):
        return f"{ARCHIVES_BASE}{raw}"
    if raw.lower().endswith(".pdf"):
        return f"{ARCHIVES_BASE}/corporate/financialresults/{raw}"
    if raw.lower().endswith((".zip", ".xml")):
        return None
    return None


def _get_pdf_url(record: dict) -> Optional[str]:
    for field in ("attachment", "fileName", "attachmentLink", "pdfLink", "link", "href", "url"):
        val = record.get(field, "")
        if val and isinstance(val, str):
            url = _normalise_url(val)
            if url:
                return url
    for val in record.values():
        if isinstance(val, dict):
            found = _get_pdf_url(val)
            if found:
                return found
    return None


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            pages = [pg.extract_text() or "" for pg in pdf.pages[:80]]
            text  = "\n\n".join(pages)
            if text.strip():
                return text
    except Exception:
        pass
    return ""


# ══════════════════════════════════════════════════════════════════════════════
#  FISCAL PERIOD HELPERS  (for inferring period from NSE record fields)
# ══════════════════════════════════════════════════════════════════════════════

def _guess_fy(record: dict) -> str:
    for field in ("year", "fyYear", "fromDate", "toDate", "period",
                  "submissionDate", "date", "seDate"):
        val = str(record.get(field, "")).strip()
        if not val or val == "None":
            continue
        m = re.search(r"20\d{2}", val)
        if m:
            yr = int(m.group())
            for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
                try:
                    dt = datetime.strptime(val[:11], fmt)
                    return _fy_label(dt.year + 1 if dt.month >= 4 else dt.year)
                except Exception:
                    continue
            return _fy_label(yr)
    return _fy_label(_current_fy_int())


def _guess_fq(record: dict) -> str:
    for field in ("period", "quarterEnded", "toDate", "fromDate", "date"):
        val = str(record.get(field, "")).strip()
        if not val or val == "None":
            continue
        m = re.search(r"Q[1-4]", val, re.IGNORECASE)
        if m:
            return m.group().upper()
        for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
            try:
                dt = datetime.strptime(val[:11], fmt)
                q  = {4:1,5:1,6:1, 7:2,8:2,9:2, 10:3,11:3,12:3, 1:4,2:4,3:4}[dt.month]
                return f"Q{q}"
            except Exception:
                continue
    return ""


# ══════════════════════════════════════════════════════════════════════════════
#  GUIDANCE EXTRACTION  (Claude Haiku → structured JSON → DuckDB)
# ══════════════════════════════════════════════════════════════════════════════

def _build_guidance_prompt(symbol: str, text: str, quarter_label: str) -> str:
    """
    Build a guidance-extraction prompt that always references the correct
    fiscal years — derived at runtime from today's date, never hardcoded.
    """
    cur_fy  = _current_fy_int()                   # e.g. 2027
    next_fy = cur_fy + 1                           # e.g. 2028
    cur_lbl = _fy_label(cur_fy)                    # e.g. "FY27"
    nxt_lbl = _fy_label(next_fy)                   # e.g. "FY28"

    metrics_str = "\n".join(f"  - {m}" for m in GUIDANCE_METRICS)

    return f"""You are a senior equity research analyst specialising in Indian listed companies.

Extract ALL quantitative forward-looking guidance from this earnings call transcript.

Context:
  Company : {symbol}
  Quarter : {quarter_label}   (most recently completed as of today)
  Current FY in progress : {cur_lbl}   (ends March {cur_fy})
  Next FY                : {nxt_lbl}   (ends March {next_fy})

Rules:
1. Only extract FUTURE guidance — not historical results.
2. Growth rates as decimals: 15% = 0.15, not 15.
3. Margins as decimals: 4.2% NIM = 0.042.
4. Absolute values (capex, etc.) in ₹ Crore as-is (e.g. 2000 for ₹2000 Cr).
5. If management says "next year" or "FY{str(cur_fy)[2:]}", map fiscal_year = {cur_fy}.
6. If guidance spans multiple years, create one entry per year.
7. confidence = "explicit" if they state a number, "implied" if inferable.
8. metric must be one of:
{metrics_str}

Return ONLY a valid JSON array — no markdown, no explanation.
If no guidance found, return [].

Example:
[
  {{
    "metric": "loan_book_growth",
    "value": 0.15,
    "unit": "pct",
    "fiscal_year": {cur_fy},
    "confidence": "explicit",
    "verbatim_quote": "We expect our loan book to grow by 15% in {cur_lbl}"
  }},
  {{
    "metric": "net_interest_margin",
    "value": 0.042,
    "unit": "pct",
    "fiscal_year": {cur_fy},
    "confidence": "implied",
    "verbatim_quote": "NIM should remain stable around 4.2% over the year"
  }}
]

TRANSCRIPT (first 12000 chars):
{text[:12000]}"""


def _extract_guidance_claude(
    symbol: str,
    text: str,
    quarter_label: str,
    source_doc_type: str = "concall",
) -> list[dict]:
    """
    Call Claude Haiku to extract structured guidance from transcript text.
    Returns list of guidance dicts ready for DB insert, empty list on failure.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key or not text.strip():
        return []

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)

        prompt = _build_guidance_prompt(symbol, text, quarter_label)

        msg = client.messages.create(
            model   = "claude-haiku-4-5-20251001",
            max_tokens = 1024,
            messages = [{"role": "user", "content": prompt}],
        )

        raw = msg.content[0].text.strip()

        # Strip any accidental markdown fences
        raw = re.sub(r"^```json\s*", "", raw)
        raw = re.sub(r"```$", "", raw).strip()

        items = json.loads(raw)
        if not isinstance(items, list):
            return []

        # Validate and tag each item
        validated = []
        for item in items:
            metric   = str(item.get("metric", "other")).lower()
            value    = item.get("value")
            fy       = item.get("fiscal_year")
            conf     = item.get("confidence", "implied")
            quote    = item.get("verbatim_quote", "")
            unit     = item.get("unit", "pct")

            if value is None or fy is None:
                continue
            try:
                value = float(value)
                fy    = int(fy)
            except (ValueError, TypeError):
                continue

            validated.append({
                "symbol":          symbol,
                "fiscal_year":     fy,
                "metric":          metric,
                "value":           value,
                "unit":            unit,
                "confidence":      conf,
                "source_doc_type": source_doc_type,
                "source_quarter":  quarter_label,
                "verbatim_quote":  quote[:500],
            })

        return validated

    except Exception as exc:
        print(f"[Guidance] Claude extraction failed for {symbol}: {exc}")
        return []


def _write_guidance_to_db(rows: list[dict]) -> int:
    """
    Upsert guidance rows into the DuckDB guidance table.
    Returns number of rows written.
    """
    if not rows:
        return 0

    db_path = os.environ.get(
        "LOCAL_DB_PATH",
        os.path.join(os.path.dirname(__file__), "..", "india_market.duckdb")
    )
    db_path = os.path.abspath(db_path)
    if not os.path.exists(db_path):
        print(f"[Guidance] DB not found at {db_path}")
        return 0

    try:
        import duckdb
        con = duckdb.connect(db_path, read_only=False)
        written = 0
        for r in rows:
            con.execute("""
                INSERT INTO guidance
                    (symbol, fiscal_year, metric, value, unit, confidence,
                     source_doc_type, source_quarter, verbatim_quote, extracted_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT (symbol, fiscal_year, metric, source_quarter)
                DO UPDATE SET
                    value          = excluded.value,
                    confidence     = excluded.confidence,
                    verbatim_quote = excluded.verbatim_quote,
                    extracted_at   = CURRENT_TIMESTAMP
            """, [
                r["symbol"], r["fiscal_year"], r["metric"], r["value"],
                r["unit"], r["confidence"], r["source_doc_type"],
                r["source_quarter"], r["verbatim_quote"],
            ])
            written += 1
        con.close()
        return written
    except Exception as exc:
        print(f"[Guidance] DB write failed: {exc}")
        return 0


# ══════════════════════════════════════════════════════════════════════════════
#  FINRPTANALYSER INGEST HELPER
# ══════════════════════════════════════════════════════════════════════════════

def _post_ingest(
    symbol: str, doc_type: str, title: str,
    text: str, b64: str, fy: str, fq: str, source_url: str,
) -> Optional[dict]:
    payload: dict = {
        "company_symbol": symbol,
        "doc_type":       doc_type,
        "title":          title,
        "fiscal_year":    fy,
        "fiscal_quarter": fq,
        "source_url":     source_url,
        "metadata":       {"auto_ingest": True, "ingested_at": datetime.now().isoformat()},
    }
    if text and text.strip():
        payload["text_content"] = text
    elif b64:
        payload["file_content"] = b64
    else:
        return None
    try:
        r = requests.post(INGEST_ENDPOINT, json=payload, timeout=300)
        return r.json() if r.status_code in (200, 201) else None
    except Exception:
        return None


# ══════════════════════════════════════════════════════════════════════════════
#  BACKGROUND INGEST JOB
# ══════════════════════════════════════════════════════════════════════════════

def _run_ingest_job(job_id: str, symbol: str) -> None:
    """
    Full 5-step pipeline:
      1. Annual report
      2. Quarterly results
      3. Investor PPT
      4. Concall transcript
      5. Guidance extraction → DuckDB
    """
    job    = _JOBS[job_id]
    job["status"] = "running"
    steps  = job["steps"]

    # Track the concall text for guidance extraction in step 5
    concall_text          = ""
    concall_quarter_label = _last_completed_quarter()   # auto-computed, e.g. "Q4FY26"

    try:
        # ── NSE session ───────────────────────────────────────────────────
        steps.append({"step": "nse_session", "status": "running"})
        session = _get_nse_session()
        steps[-1]["status"] = "done"

        # ─────────────────────────────────────────────────────────────────
        # Step 1 — Annual report
        # ─────────────────────────────────────────────────────────────────
        steps.append({"step": "annual_report", "status": "running"})
        try:
            records = _fetch_annual_reports(session, symbol)
            time.sleep(1)
            if records:
                rec     = records[0]
                pdf_url = _get_pdf_url(rec)
                fy      = _guess_fy(rec)
                title   = (rec.get("fileDescription") or rec.get("desc") or
                           f"{symbol} Annual Report {fy}")
                if pdf_url:
                    pr = session.get(pdf_url, timeout=60, headers=PDF_HEADERS)
                    if pr.status_code == 200:
                        pdf_bytes = pr.content
                        text      = _extract_pdf_text(pdf_bytes)
                        b64       = base64.b64encode(pdf_bytes).decode() if not text.strip() else ""
                        resp      = _post_ingest(symbol, "annual_report", title,
                                                  text, b64, fy, "", pdf_url)
                        steps[-1].update({"status": "done", "result": resp})
                    else:
                        steps[-1].update({"status": "skipped", "reason": f"PDF HTTP {pr.status_code}"})
                else:
                    steps[-1].update({"status": "skipped", "reason": "no PDF URL"})
            else:
                steps[-1].update({"status": "skipped", "reason": "no NSE records"})
        except Exception as e:
            steps[-1].update({"status": "error", "error": str(e)})

        # ─────────────────────────────────────────────────────────────────
        # Step 2 — Quarterly results
        # ─────────────────────────────────────────────────────────────────
        steps.append({"step": "quarterly_results", "status": "running"})
        try:
            records = _fetch_quarterly_results(session, symbol)
            time.sleep(1)
            if records:
                rec     = records[0]
                pdf_url = _get_pdf_url(rec)
                fy      = _guess_fy(rec)
                fq      = _guess_fq(rec)
                period  = f"{fq} {fy}" if fq else fy
                title   = (rec.get("fileDescription") or rec.get("desc") or
                           f"{symbol} Results {period}")
                if pdf_url:
                    pr = session.get(pdf_url, timeout=60, headers=PDF_HEADERS)
                    if pr.status_code == 200:
                        pdf_bytes = pr.content
                        text      = _extract_pdf_text(pdf_bytes)
                        b64       = base64.b64encode(pdf_bytes).decode() if not text.strip() else ""
                        resp      = _post_ingest(symbol, "nse_filing", title,
                                                  text, b64, fy, fq, pdf_url)
                        steps[-1].update({"status": "done", "result": resp})
                    else:
                        steps[-1].update({"status": "skipped", "reason": f"PDF HTTP {pr.status_code}"})
                else:
                    steps[-1].update({"status": "skipped", "reason": "no PDF URL"})
            else:
                steps[-1].update({"status": "skipped", "reason": "no NSE records"})
        except Exception as e:
            steps[-1].update({"status": "error", "error": str(e)})

        # ─────────────────────────────────────────────────────────────────
        # Step 3 — Investor PPT
        # ─────────────────────────────────────────────────────────────────
        steps.append({"step": "investor_ppt", "status": "running"})
        try:
            records = _fetch_investor_ppts(session, symbol)
            time.sleep(1)
            if records:
                rec     = records[0]
                pdf_url = _get_pdf_url(rec)
                fy      = _guess_fy(rec)
                fq      = _guess_fq(rec)
                title   = (rec.get("subject") or rec.get("desc") or
                           f"{symbol} Investor Presentation {fy}")
                if pdf_url:
                    pr = session.get(pdf_url, timeout=60, headers=PDF_HEADERS)
                    if pr.status_code == 200:
                        pdf_bytes = pr.content
                        text      = _extract_pdf_text(pdf_bytes)
                        b64       = base64.b64encode(pdf_bytes).decode() if not text.strip() else ""
                        resp      = _post_ingest(symbol, "investor_ppt", title,
                                                  text, b64, fy, fq, pdf_url)
                        steps[-1].update({"status": "done", "result": resp})
                    else:
                        steps[-1].update({"status": "skipped", "reason": f"PDF HTTP {pr.status_code}"})
                else:
                    steps[-1].update({"status": "skipped", "reason": "no PDF URL"})
            else:
                steps[-1].update({"status": "skipped", "reason": "no investor ppt found"})
        except Exception as e:
            steps[-1].update({"status": "error", "error": str(e)})

        # ─────────────────────────────────────────────────────────────────
        # Step 4 — Concall transcript
        # ─────────────────────────────────────────────────────────────────
        steps.append({"step": "concall_transcript", "status": "running"})
        try:
            records = _fetch_concall_transcripts(session, symbol)
            time.sleep(1)
            if records:
                rec     = records[0]    # most recent
                pdf_url = _get_pdf_url(rec)
                fy      = _guess_fy(rec)
                fq      = _guess_fq(rec)
                if fq and fy:
                    concall_quarter_label = f"{fq}{fy}"   # e.g. "Q4FY26"
                title   = (rec.get("subject") or rec.get("desc") or
                           f"{symbol} Concall Transcript {concall_quarter_label}")
                if pdf_url:
                    pr = session.get(pdf_url, timeout=90, headers=PDF_HEADERS)
                    if pr.status_code == 200:
                        pdf_bytes    = pr.content
                        concall_text = _extract_pdf_text(pdf_bytes)
                        b64          = base64.b64encode(pdf_bytes).decode() if not concall_text.strip() else ""
                        resp         = _post_ingest(symbol, "concall", title,
                                                     concall_text, b64, fy, fq, pdf_url)
                        steps[-1].update({
                            "status":  "done",
                            "result":  resp,
                            "quarter": concall_quarter_label,
                            "chars":   len(concall_text),
                        })
                    else:
                        steps[-1].update({"status": "skipped", "reason": f"PDF HTTP {pr.status_code}"})
                else:
                    steps[-1].update({"status": "skipped", "reason": "no PDF URL"})
            else:
                steps[-1].update({"status": "skipped",
                                   "reason": "no concall transcript filed on NSE in last 15 months"})
        except Exception as e:
            steps[-1].update({"status": "error", "error": str(e)})

        # ─────────────────────────────────────────────────────────────────
        # Step 5 — Guidance extraction → DuckDB
        # ─────────────────────────────────────────────────────────────────
        steps.append({"step": "guidance_extraction", "status": "running"})
        try:
            if concall_text.strip():
                guidance_rows = _extract_guidance_claude(
                    symbol, concall_text, concall_quarter_label, "concall"
                )
                n_written = _write_guidance_to_db(guidance_rows)
                steps[-1].update({
                    "status":         "done",
                    "items_extracted": len(guidance_rows),
                    "items_written":   n_written,
                    "quarter":         concall_quarter_label,
                    "preview": [
                        f"{r['metric']}={r['value']} ({r['confidence']})"
                        for r in guidance_rows[:5]
                    ],
                })
            else:
                steps[-1].update({
                    "status": "skipped",
                    "reason": "no concall text available for extraction",
                })
        except Exception as e:
            steps[-1].update({"status": "error", "error": str(e)})

        # ── Done ──────────────────────────────────────────────────────────
        job["status"]       = "completed"
        job["completed_at"] = datetime.now().isoformat()

    except Exception as e:
        job["status"]       = "failed"
        job["error"]        = str(e)
        job["completed_at"] = datetime.now().isoformat()


# ══════════════════════════════════════════════════════════════════════════════
#  API ROUTES
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/api/auto-ingest")
async def trigger_auto_ingest(
    symbol: str = Query(..., description="NSE symbol, e.g. HDFCBANK"),
    background_tasks: BackgroundTasks = None,
):
    """
    Trigger 5-step background pipeline for a symbol:
      annual report → quarterly results → investor ppt →
      concall transcript → guidance extraction → DuckDB
    Poll /api/auto-ingest/status?job_id=<id> for progress.
    """
    sym = symbol.strip().upper()
    if not sym:
        raise HTTPException(status_code=400, detail="symbol is required")

    for job_id, job in _JOBS.items():
        if job["symbol"] == sym and job["status"] == "running":
            return {"job_id": job_id, "status": "running", "message": "already in progress"}

    job_id = str(uuid.uuid4())
    _JOBS[job_id] = {
        "job_id":       job_id,
        "symbol":       sym,
        "status":       "queued",
        "steps":        [],
        "error":        None,
        "started_at":   datetime.now().isoformat(),
        "completed_at": None,
        "fiscal_context": {
            "current_quarter":        _current_quarter_label(),
            "last_completed_quarter": _last_completed_quarter(),
            "current_fy":             _current_fy_int(),
        },
    }

    loop = asyncio.get_event_loop()
    loop.run_in_executor(None, _run_ingest_job, job_id, sym)

    return {
        "job_id":   job_id,
        "symbol":   sym,
        "status":   "queued",
        "message":  f"5-step pipeline started for {sym}",
        "context":  _JOBS[job_id]["fiscal_context"],
        "poll_url": f"/api/auto-ingest/status?job_id={job_id}",
    }


@router.get("/api/auto-ingest/status")
def ingest_status(job_id: str = Query(...)):
    """Poll status of an auto-ingest job."""
    if job_id not in _JOBS:
        raise HTTPException(status_code=404, detail="job_id not found")
    return _JOBS[job_id]
