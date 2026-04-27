"""
NSE Auto-Ingest Route
=====================
FastAPI router that provides an on-demand document fetching and ingestion
endpoint for FinRptAnalyser.

Endpoints:
  GET  /api/auto-ingest?symbol=HDFCBANK
      → Triggers background ingest of latest NSE docs for the given symbol
      → Returns a job_id for status polling
  GET  /api/auto-ingest/status?job_id=<id>
      → Returns current status + progress of a background ingest job
"""

import asyncio
import base64
import io
import json
import time
import uuid
from datetime import datetime, timedelta
from typing import Optional

import requests
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from fastapi.responses import JSONResponse

router = APIRouter(tags=["nse-ingest"])

# ── In-memory job tracker ─────────────────────────────────────────────────────
# Holds status for running / recently completed jobs.
# { job_id: { status, symbol, steps, error, started_at, completed_at } }
_JOBS: dict[str, dict] = {}

# ── Config ────────────────────────────────────────────────────────────────────
FINRPT_BASE      = "http://localhost:3000"
INGEST_ENDPOINT  = f"{FINRPT_BASE}/api/promise-tracker/ingest"
NSE_BASE         = "https://www.nseindia.com"
ARCHIVES_BASE    = "https://nsearchives.nseindia.com"

NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9,hi;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer": "https://www.nseindia.com/",
    "Connection": "keep-alive",
}

PDF_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/pdf,*/*",
    "Referer": "https://www.nseindia.com/",
}


# ── NSE session helper ────────────────────────────────────────────────────────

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


# ── NSE fetch helpers ─────────────────────────────────────────────────────────

def _fetch_annual_reports(session: requests.Session, symbol: str) -> list[dict]:
    url = f"{NSE_BASE}/api/annual-reports?index=equities&symbol={symbol}"
    try:
        r = session.get(url, timeout=15)
        if r.status_code != 200:
            return []
        data = r.json()
        if isinstance(data, dict):
            return data.get("data", [])
        return data if isinstance(data, list) else []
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
        if isinstance(data, dict):
            return data.get("data", data.get("results", []))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _fetch_investor_ppts(session: requests.Session, symbol: str) -> list[dict]:
    to_dt   = datetime.now()
    from_dt = to_dt - timedelta(days=365)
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
        keywords = [
            "investor presentation", "analyst meet", "investor day",
            "earnings presentation", "results presentation",
        ]
        return [
            row for row in rows
            if any(
                kw in (row.get("subject", "") + " " + row.get("desc", "")).lower()
                for kw in keywords
            )
        ]
    except Exception:
        return []


# ── PDF URL + text extraction ─────────────────────────────────────────────────

# NSE uses different base paths for different document types
_NSE_ATTACHMENT_BASES = [
    f"{ARCHIVES_BASE}/corporate/financialresults/",   # quarterly results
    f"{ARCHIVES_BASE}/corporate/annualreports/",      # annual reports
    f"{ARCHIVES_BASE}/corporate/",                    # generic fallback
    f"{ARCHIVES_BASE}/",
]


def _normalise_url(raw: str) -> Optional[str]:
    """Convert a raw NSE filename/path to a full downloadable URL."""
    raw = raw.strip()
    if not raw or raw.lower() in ("null", "none", "na", "-"):
        return None
    # Already a full URL
    if raw.startswith("http"):
        return raw
    # Absolute path
    if raw.startswith("/"):
        return f"{ARCHIVES_BASE}{raw}"
    # Bare filename ending in .pdf — try financial-results path first
    if raw.lower().endswith(".pdf"):
        return f"{ARCHIVES_BASE}/corporate/financialresults/{raw}"
    # .zip (XBRL) — skip
    if raw.lower().endswith(".zip") or raw.lower().endswith(".xml"):
        return None
    return None


def _get_pdf_url(record: dict) -> Optional[str]:
    """
    Extract PDF URL from an NSE API record.
    NSE uses different field names across endpoints:
      annual-reports           → fileName
      corporates-financial-results → attachment (bare filename, no path)
      corporate-announcements  → attachment or attachmentLink
    """
    # Priority order — check most specific fields first
    for field in (
        "attachment",          # financial results & announcements
        "fileName",            # annual reports
        "attachmentLink",      # some announcement formats
        "pdfLink",
        "link",
        "href",
        "url",
    ):
        val = record.get(field, "")
        if val and isinstance(val, str):
            url = _normalise_url(val)
            if url:
                return url

    # Recurse one level into nested dicts (e.g. record["metadata"]["fileName"])
    for key, val in record.items():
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
            text = "\n\n".join(pages)
            if text.strip():
                return text
    except ImportError:
        pass
    except Exception:
        pass
    return ""


# ── Fiscal period helpers ─────────────────────────────────────────────────────

def _guess_fy(record: dict) -> str:
    import re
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
                    return f"FY{str(dt.year + 1)[2:]}" if dt.month >= 4 else f"FY{str(dt.year)[2:]}"
                except Exception:
                    continue
            return f"FY{str(yr)[2:]}"
    return f"FY{str(datetime.now().year)[2:]}"


def _guess_fq(record: dict) -> str:
    import re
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
                q = {4:1,5:1,6:1,7:2,8:2,9:2,10:3,11:3,12:3,1:4,2:4,3:4}[dt.month]
                return f"Q{q}"
            except Exception:
                continue
    return ""


# ── Ingest helper ─────────────────────────────────────────────────────────────

def _post_ingest(
    symbol: str,
    doc_type: str,
    title: str,
    text: str,
    b64: str,
    fy: str,
    fq: str,
    source_url: str,
) -> Optional[dict]:
    payload: dict = {
        "company_symbol": symbol,
        "doc_type": doc_type,
        "title": title,
        "fiscal_year": fy,
        "fiscal_quarter": fq,
        "source_url": source_url,
        "metadata": {"auto_ingest": True, "ingested_at": datetime.now().isoformat()},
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


# ── Background task ───────────────────────────────────────────────────────────

def _run_ingest_job(job_id: str, symbol: str) -> None:
    """Run full NSE fetch + ingest for one symbol. Updates _JOBS dict."""
    job = _JOBS[job_id]
    job["status"] = "running"
    steps = job["steps"]

    try:
        # ── NSE session ───────────────────────────────────────────
        steps.append({"step": "nse_session", "status": "running"})
        session = _get_nse_session()
        steps[-1]["status"] = "done"

        # ── 1. Annual report ──────────────────────────────────────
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
                        resp      = _post_ingest(symbol, "annual_report", title, text, b64,
                                                  fy, "", pdf_url)
                        steps[-1]["status"] = "done"
                        steps[-1]["result"] = resp
                    else:
                        steps[-1]["status"] = "skipped"
                        steps[-1]["reason"] = f"PDF HTTP {pr.status_code}"
                else:
                    steps[-1]["status"] = "skipped"
                    steps[-1]["reason"] = "no PDF URL"
            else:
                steps[-1]["status"] = "skipped"
                steps[-1]["reason"] = "no NSE records"
        except Exception as e:
            steps[-1]["status"] = "error"
            steps[-1]["error"] = str(e)

        # ── 2. Quarterly results ──────────────────────────────────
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
                        resp      = _post_ingest(symbol, "nse_filing", title, text, b64,
                                                  fy, fq, pdf_url)
                        steps[-1]["status"] = "done"
                        steps[-1]["result"] = resp
                    else:
                        steps[-1]["status"] = "skipped"
                        steps[-1]["reason"] = f"PDF HTTP {pr.status_code}"
                else:
                    steps[-1]["status"] = "skipped"
                    steps[-1]["reason"] = "no PDF URL"
            else:
                steps[-1]["status"] = "skipped"
                steps[-1]["reason"] = "no NSE records"
        except Exception as e:
            steps[-1]["status"] = "error"
            steps[-1]["error"] = str(e)

        # ── 3. Investor presentation ──────────────────────────────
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
                        resp      = _post_ingest(symbol, "investor_ppt", title, text, b64,
                                                  fy, fq, pdf_url)
                        steps[-1]["status"] = "done"
                        steps[-1]["result"] = resp
                    else:
                        steps[-1]["status"] = "skipped"
                        steps[-1]["reason"] = f"PDF HTTP {pr.status_code}"
                else:
                    steps[-1]["status"] = "skipped"
                    steps[-1]["reason"] = "no PDF URL"
            else:
                steps[-1]["status"] = "skipped"
                steps[-1]["reason"] = "no investor ppt announcements found"
        except Exception as e:
            steps[-1]["status"] = "error"
            steps[-1]["error"] = str(e)

        # ── Done ──────────────────────────────────────────────────
        job["status"] = "completed"
        job["completed_at"] = datetime.now().isoformat()

    except Exception as e:
        job["status"] = "failed"
        job["error"] = str(e)
        job["completed_at"] = datetime.now().isoformat()


# ── API routes ────────────────────────────────────────────────────────────────

@router.get("/api/auto-ingest")
async def trigger_auto_ingest(
    symbol: str = Query(..., description="NSE symbol, e.g. HDFCBANK"),
    background_tasks: BackgroundTasks = None,
):
    """
    Trigger background NSE document fetch + FinRptAnalyser ingest for a symbol.
    Returns a job_id; poll /api/auto-ingest/status?job_id=<id> for progress.
    """
    sym = symbol.strip().upper()
    if not sym:
        raise HTTPException(status_code=400, detail="symbol is required")

    # If there's already a running job for this symbol, return it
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
    }

    # Run in a thread (blocking IO) without blocking the event loop
    loop = asyncio.get_event_loop()
    loop.run_in_executor(None, _run_ingest_job, job_id, sym)

    return {
        "job_id":  job_id,
        "symbol":  sym,
        "status":  "queued",
        "message": f"Fetching latest NSE documents for {sym} in background",
        "poll_url": f"/api/auto-ingest/status?job_id={job_id}",
    }


@router.get("/api/auto-ingest/status")
def ingest_status(job_id: str = Query(...)):
    """Poll status of an auto-ingest job."""
    if job_id not in _JOBS:
        raise HTTPException(status_code=404, detail="job_id not found")
    return _JOBS[job_id]
