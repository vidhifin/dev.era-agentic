#!/usr/bin/env python3
"""
=============================================================================
 Results Monitor — NSE/BSE Q4 FY26 Earnings Tracker
 Author: NewsImpact Analyser
 Version: 1.0 · April 2026
=============================================================================
 Polls NSE & BSE every N minutes for new quarterly result announcements.
 When a watched stock's results drop, it sends:
   ✉  Email to mukul.pandit@fintervue.com   (full metrics + analysis)
   💬 WhatsApp/SMS to +91-9972139318        (brief 1-paragraph summary)

 SETUP (one-time):
   1. pip install requests twilio yagmail beautifulsoup4 lxml
   2. Edit config.json with your Gmail app password + Twilio credentials
   3. python results_monitor.py

 SCHEDULE (runs automatically):
   • Mac/Linux: Add to crontab → */15 8-20 * * 1-5 /usr/bin/python3 /path/results_monitor.py
   • Windows:   Task Scheduler → every 15 min, 8am–8pm, weekdays
=============================================================================
"""

import os, json, time, re, logging, smtplib, sys
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from pathlib import Path

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print("Missing packages. Run: pip install requests beautifulsoup4 lxml")
    sys.exit(1)

# ─── Paths ──────────────────────────────────────────────────────────────────
BASE     = Path(__file__).parent
CONFIG   = BASE / "config.json"
SEEN     = BASE / "seen_results.json"
LOG_FILE = BASE / "results_monitor.log"

# ─── Logging ─────────────────────────────────────────────────────────────────
# File log keeps full detail; terminal shows NOTHING from the logging system —
# we use _out() below for all terminal output so we control every line exactly.
logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s  %(levelname)s  %(message)s",
    handlers=[logging.FileHandler(LOG_FILE)]   # file only — no StreamHandler
)
log = logging.getLogger(__name__)

# Silence every noisy library
for _lib in ("twilio", "twilio.http_client", "urllib3", "requests", "charset_normalizer"):
    logging.getLogger(_lib).setLevel(logging.CRITICAL)

def _out(msg: str):
    """Single-line timestamped print to terminal. This is the ONLY place
    text appears on screen — keeps output 100% under our control."""
    ts = datetime.now().strftime("%H:%M")
    print(f"{ts}  {msg}", flush=True)

# ─── Default config (written on first run if config.json missing) ─────────────
DEFAULT_CONFIG = {
    "email": {
        "smtp_server":    "smtp.gmail.com",
        "smtp_port":      587,
        "sender_email":   "YOUR_GMAIL@gmail.com",
        "sender_password":"YOUR_GMAIL_APP_PASSWORD",
        "recipient_email":"mukul.pandit@fintervue.com"
    },
    "twilio": {
        "enabled":        True,
        "account_sid":    "ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
        "auth_token":     "your_auth_token_here",
        "from_number":    "+1XXXXXXXXXX",
        "to_number":      "+919972139318",
        "use_whatsapp":   False,
        "whatsapp_from":  "whatsapp:+14155238886"
    },
    "watched_tickers":    [
        "TCS","INFY","WIPRO","HCLTECH","TECHM",
        "HDFCBANK","ICICIBANK","SBIN","KOTAKBANK","AXISBANK",
        "RELIANCE","ONGC","BPCL",
        "SUNPHARMA","CIPLA","DRREDDY",
        "TATAMOTORS","TATASTEEL","VEDL",
        "DLF","BAJFINANCE","LT","INDIGO","HAL"
    ],
    "check_interval_minutes": 15,
    "monitor_hours":      {"start": 8, "end": 20},
    "monitor_weekdays":   True
}

# ─── BSE/NSE scrape targets ───────────────────────────────────────────────────
BSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer":    "https://www.bseindia.com/",
    "Accept":     "application/json, text/plain, */*"
}
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer":    "https://www.nseindia.com/",
    "Accept":     "application/json"
}

# ─── Ticker → BSE Security Code mapping (for direct BSE links) ───────────────
BSE_CODE = {
    "TCS":"532540","INFY":"500209","WIPRO":"507685","HCLTECH":"532281",
    "TECHM":"532755","HDFCBANK":"500180","ICICIBANK":"532174","SBIN":"500112",
    "KOTAKBANK":"500247","AXISBANK":"532215","RELIANCE":"500325","ONGC":"500312",
    "BPCL":"500547","SUNPHARMA":"524715","CIPLA":"500087","DRREDDY":"500124",
    "TATAMOTORS":"500570","TATASTEEL":"500470","VEDL":"500295","DLF":"532868",
    "BAJFINANCE":"500034","LT":"500510","INDIGO":"539448","HAL":"541154",
    "HINDUNILVR":"500696","LTIM":"540005","MPHASIS":"526299","COFORGE":"532541",
    "PERSISTENT":"533179","NTPC":"532555","M&M":"500520",
}


# ═════════════════════════════════════════════════════════════════════════════
#  CONFIG & STATE
# ═════════════════════════════════════════════════════════════════════════════

def load_config():
    if not CONFIG.exists():
        CONFIG.write_text(json.dumps(DEFAULT_CONFIG, indent=2))
        log.warning(f"Created default config at {CONFIG}. EDIT IT before running!")
        print(f"\n⚠  Config file created: {CONFIG}")
        print("   → Set your Gmail App Password and Twilio credentials, then re-run.\n")
        sys.exit(0)
    return json.loads(CONFIG.read_text())

def load_seen():
    if not SEEN.exists():
        return {}
    return json.loads(SEEN.read_text())

def save_seen(seen):
    SEEN.write_text(json.dumps(seen, indent=2))


# ═════════════════════════════════════════════════════════════════════════════
#  FETCHING RESULTS FROM NSE & BSE
# ═════════════════════════════════════════════════════════════════════════════

def fetch_nse_results(session):
    """
    Fetches corporate announcements of type 'Result' from NSE.
    Returns list of dicts: {symbol, companyName, subject, date, url}
    Source: NSE Corporate Announcements API
    """
    today   = datetime.now().strftime("%d-%m-%Y")
    from_dt = (datetime.now() - timedelta(days=1)).strftime("%d-%m-%Y")
    url = (f"https://www.nseindia.com/api/corporate-announcements"
           f"?index=equities&category=Result&from_date={from_dt}&to_date={today}")
    try:
        r = session.get(url, headers=NSE_HEADERS, timeout=15)
        r.raise_for_status()
        data = r.json()
        results = []
        for item in data:
            results.append({
                "symbol":      item.get("symbol","").upper(),
                "companyName": item.get("sm_name", item.get("symbol","")),
                "subject":     item.get("subject", "Quarterly Results"),
                "date":        item.get("an_dt", today),
                "url":         f"https://www.nseindia.com/companies-listing/corporate-filings-announcements",
                "source":      "NSE"
            })
        return results
    except Exception as e:
        log.warning(f"NSE fetch failed: {e}")
        return []

_bse_fail_count = 0   # suppress repeated BSE warnings after first failure

def fetch_bse_results(session):
    """
    Fetches results from BSE. BSE API requires browser cookies so it often
    fails — NSE is the primary source. BSE is best-effort only.
    Timeout kept short (5s) so it doesn't slow down each cycle.
    """
    global _bse_fail_count
    today   = datetime.now().strftime("%Y%m%d")
    from_dt = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
    url = ("https://api.bseindia.com/BseIndiaAPI/api/AnnualReports/w"
           f"?pageno=1&strCat=Result&strPrevDate={from_dt}"
           f"&strSearch=P&strToDate={today}&strType=C&subcategory=-1")
    try:
        r = session.get(url, headers=BSE_HEADERS, timeout=5)
        r.raise_for_status()
        data = r.json()
        _bse_fail_count = 0   # reset on success
        results = []
        for item in data.get("Table", []):
            scrip = item.get("SCRIP_CD", "")
            sym   = item.get("SHORT_NAME", scrip).upper()
            results.append({
                "symbol":      sym,
                "companyName": item.get("SLONGNAME", sym),
                "subject":     item.get("NEWSSUB", "Quarterly Results"),
                "date":        item.get("NEWS_DT", today),
                "url":         f"https://www.bseindia.com/xml-data/corpfiling/AttachHis/{item.get('ATTACHMENTNAME','')}",
                "bse_code":    scrip,
                "source":      "BSE"
            })
        return results
    except Exception as e:
        _bse_fail_count += 1
        # Only warn on first failure; suppress repeats to keep logs clean
        if _bse_fail_count == 1:
            log.warning(f"BSE API unavailable (needs browser session) — using NSE as primary source.")
        else:
            log.debug(f"BSE fetch failed again (#{_bse_fail_count}): {e}")
        return []

def fetch_bse_today_calendar():
    """
    Fetches BSE Forthcoming Results calendar for TODAY.
    Returns a set of BSE short-name tickers scheduled to report today.
    Returns empty set if the API is unavailable (caller treats this as "no filter").

    Data source: https://www.bseindia.com/corporates/Forth_Results.html
    Underlying API tried in order:
      1. api.bseindia.com ForthResults endpoint
      2. NSE event-calendar (fallback)
    """
    today_ymd = datetime.now().strftime("%Y%m%d")            # 20260416
    today_dmy = datetime.now().strftime("%d/%m/%Y")          # 16/04/2026
    today_iso = datetime.now().strftime("%Y-%m-%d")          # 2026-04-16

    tickers = set()

    # ── BSE Forthcoming Results API ───────────────────────────────────────────
    bse_urls = [
        f"https://api.bseindia.com/BseIndiaAPI/api/ForthResults/w?strdate={today_ymd}",
        "https://api.bseindia.com/BseIndiaAPI/api/ForthResults/w",
    ]
    for url in bse_urls:
        try:
            r = requests.get(url, headers=BSE_HEADERS, timeout=6)
            if r.status_code != 200:
                continue
            data = r.json()
            rows = data if isinstance(data, list) else data.get("Table", data.get("table", []))
            if not rows:
                continue
            for item in rows:
                # Accept rows whose meeting/board date matches today
                meeting_dt = str(item.get("MEETING_DATE", item.get("DATE", item.get("bdDate", ""))))
                if today_ymd in meeting_dt or today_dmy in meeting_dt or today_iso in meeting_dt:
                    sym = (item.get("SHORT_NAME") or item.get("SYMBOL") or "").strip().upper()
                    if sym:
                        tickers.add(sym)
            if tickers:
                log.debug(f"BSE calendar: {len(tickers)} companies scheduled today")
                return tickers
        except Exception as e:
            log.debug(f"BSE calendar attempt failed ({url}): {e}")

    # ── NSE event calendar fallback ───────────────────────────────────────────
    try:
        nse_url = "https://www.nseindia.com/api/event-calendar"
        r = requests.get(nse_url, headers=NSE_HEADERS, timeout=8)
        if r.status_code == 200:
            events = r.json() if isinstance(r.json(), list) else r.json().get("data", [])
            for ev in events:
                ev_date = str(ev.get("date", ev.get("bfDt", "")))
                ev_type = str(ev.get("purpose", ev.get("type", ""))).lower()
                if (today_iso in ev_date or today_dmy in ev_date) and "result" in ev_type:
                    sym = str(ev.get("symbol", "")).strip().upper()
                    if sym:
                        tickers.add(sym)
            if tickers:
                log.debug(f"NSE calendar: {len(tickers)} companies scheduled today")
                return tickers
    except Exception as e:
        log.debug(f"NSE calendar fallback failed: {e}")

    log.debug("Calendar unavailable — will rely on priority_tickers / watch_all setting.")
    return set()


def fetch_announcement_text(session, url, source="BSE"):
    """
    Fetches the actual announcement page/PDF text for metric extraction.
    For PDFs, extracts text using plain text fallback.
    """
    try:
        r = session.get(url, headers=BSE_HEADERS if source=="BSE" else NSE_HEADERS, timeout=20)
        soup = BeautifulSoup(r.text, "lxml")
        return soup.get_text(separator=" ", strip=True)[:8000]
    except Exception as e:
        log.warning(f"Could not fetch announcement text: {e}")
        return ""


# ═════════════════════════════════════════════════════════════════════════════
#  METRICS EXTRACTION
# ═════════════════════════════════════════════════════════════════════════════

# ── Known-bad values that appear in BSE page boilerplate ──────────────────────
BAD_VALUES = {
    "24231.30","24231","24231.3","0.00","0.0","0","1","2","3","4","5","100",
    "1000","999","52","51","50","48","200","300","500","400","600","700","800"
}

# ── Sector type mapping for sector-aware metric extraction ────────────────────
SECTOR_TYPE = {
    "ICICIGI":"insurance_general", "HDFCLIFE":"insurance_life",
    "SBILIFE":"insurance_life",    "KOTAKLIFE":"insurance_life",
    "HDFCBANK":"bank",  "ICICIBANK":"bank",  "SBIN":"bank",
    "KOTAKBANK":"bank", "AXISBANK":"bank",   "INDUSINDBK":"bank",
    "BANDHANBNK":"bank","BAJFINANCE":"nbfc", "BAJAJFINSV":"nbfc",
    "CHOLAFIN":"nbfc",
    "INFY":"it",  "TCS":"it",     "WIPRO":"it",  "HCLTECH":"it",
    "TECHM":"it", "LTIM":"it",    "MPHASIS":"it","PERSISTENT":"it","COFORGE":"it",
    "HDFCAMC":"amc", "CRISIL":"general", "ANGELONE":"general",
    "WAAREERTL":"general",
    "ONGC":"oil", "OIL":"oil",    "BPCL":"omc",  "IOC":"omc",
    "RELIANCE":"conglomerate",
    "RIIL":"general", "RELINFRA":"general", "BOMBWIR":"general",
}

def sector_type(ticker):
    return SECTOR_TYPE.get(ticker, "general")

def _extract_number(text, keyword_pattern, min_val=0.01, max_val=500000):
    """
    Extracts a numeric value that appears within 60 chars AFTER a keyword.
    Strict context window prevents picking up page boilerplate.
    Returns None if not found or fails plausibility check.
    """
    pattern = (rf"(?:{keyword_pattern})"
               r"[^0-9]{0,60}?"
               r"(?:RS\.?\s*|INR\s*)?"
               r"(\d{1,6}(?:,\d{2,3})*(?:\.\d{1,2})?)"
               r"\s*(?:CR(?:ORE)?|LAKHS?)?")
    m = re.search(pattern, text.upper())
    if not m:
        return None
    val_str = m.group(1).replace(",", "")
    try:
        val = float(val_str)
    except ValueError:
        return None
    if val_str in BAD_VALUES:
        return None
    if not (min_val <= val <= max_val):
        return None
    return val_str

def _extract_pct(text, keyword_pattern):
    """Extracts a percentage (0–200%) near a keyword."""
    pattern = (rf"(?:{keyword_pattern})"
               r".{0,80}?"
               r"(\d{1,3}(?:\.\d{1,2})?)\s*%")
    m = re.search(pattern, text.upper())
    if not m:
        return None
    val = float(m.group(1))
    if not (0 < val < 200):
        return None
    return m.group(1)

def _extract_growth(text, metric_keyword):
    """Extracts YoY growth % for a given metric."""
    pattern = (rf"(?:{metric_keyword})"
               r".{{0,100}}?"
               r"(?:GREW|GROWTH|UP|ROSE|INCREASED?|JUMPED?|SURGED?|DECLINED?|DOWN|FELL?)"
               r".{{0,30}}?"
               r"(\d{{1,3}}(?:\.\d{{1,2}})?)\s*%")
    m = re.search(pattern, text.upper())
    if not m:
        return None
    return m.group(1)

def extract_metrics(text, company_name, ticker=""):
    """
    Master extraction function — dispatches to sector-specific extractors.
    All numbers validated for plausibility and against known bad values.
    """
    if not text or len(text.strip()) < 150:
        return {}

    stype = sector_type(ticker)

    if   stype in ("insurance_general",):  return _extract_insurance_general(text)
    elif stype in ("insurance_life",):      return _extract_insurance_life(text)
    elif stype == "bank":                   return _extract_bank(text)
    elif stype == "nbfc":                   return _extract_nbfc(text)
    elif stype == "it":                     return _extract_it(text)
    elif stype == "oil":                    return _extract_oil(text)
    elif stype == "omc":                    return _extract_omc(text)
    else:                                   return _extract_general(text)

def _extract_general(t):
    return {k:v for k,v in {
        "revenue":     _extract_number(t, r"NET SALES|REVENUE FROM OPERATIONS|TOTAL REVENUE|TOTAL INCOME|NET REVENUE"),
        "ebitda":      _extract_number(t, r"EBITDA|OPERATING PROFIT"),
        "ebitda_margin":_extract_pct(t,  r"EBITDA MARGIN|OPERATING MARGIN"),
        "pat":         _extract_number(t, r"NET PROFIT|PROFIT AFTER TAX|PAT|PROFIT FOR THE (?:PERIOD|QUARTER|YEAR)"),
        "eps":         _extract_number(t, r"BASIC EPS|DILUTED EPS|EARNINGS PER SHARE", 1.0, 5000),
        "revenue_yoy": _extract_growth(t, r"REVENUE|SALES|TOTAL INCOME"),
        "pat_yoy":     _extract_growth(t, r"NET PROFIT|PAT|PROFIT AFTER TAX"),
        "dividend":    _extract_number(t, r"DIVIDEND(?:\s+OF)?", 0.1, 500),
    }.items() if v is not None}

def _extract_insurance_general(t):
    """ICICI Lombard, New India Assurance etc — General Insurance."""
    return {k:v for k,v in {
        "gwp":              _extract_number(t, r"GROSS WRITTEN PREMIUM|GWP"),
        "nwp":              _extract_number(t, r"NET WRITTEN PREMIUM|NWP"),
        "pat":              _extract_number(t, r"NET PROFIT|PROFIT AFTER TAX|PAT"),
        "pat_yoy":          _extract_growth(t, r"NET PROFIT|PAT|PROFIT"),
        "combined_ratio":   _extract_pct(t,  r"COMBINED RATIO"),
        "loss_ratio":       _extract_pct(t,  r"LOSS RATIO|CLAIMS RATIO"),
        "expense_ratio":    _extract_pct(t,  r"EXPENSE RATIO"),
        "investment_income":_extract_number(t, r"INVESTMENT INCOME|INCOME FROM INVESTMENTS"),
        "solvency_ratio":   _extract_number(t, r"SOLVENCY RATIO", 0.5, 20),
        "eps":              _extract_number(t, r"BASIC EPS|DILUTED EPS|EARNINGS PER SHARE", 1.0, 5000),
    }.items() if v is not None}

def _extract_insurance_life(t):
    """HDFC Life, SBI Life etc — Life Insurance."""
    return {k:v for k,v in {
        "nwp":          _extract_number(t, r"NET WRITTEN PREMIUM|NET PREMIUM|NWP"),
        "pat":          _extract_number(t, r"NET PROFIT|PROFIT AFTER TAX|PAT"),
        "pat_yoy":      _extract_growth(t, r"NET PROFIT|PAT"),
        "aum":          _extract_number(t, r"ASSETS UNDER MANAGEMENT|AUM"),
        "vob":          _extract_number(t, r"VALUE OF NEW BUSINESS|VNB|VoNB"),
        "persistency":  _extract_pct(t,  r"PERSISTENCY|13TH MONTH PERSISTENCY"),
        "solvency":     _extract_number(t, r"SOLVENCY RATIO|SOLVENCY MARGIN", 0.5, 20),
        "eps":          _extract_number(t, r"BASIC EPS|EPS", 0.01, 5000),
    }.items() if v is not None}

def _extract_bank(t):
    """HDFC Bank, SBI, ICICI Bank etc."""
    return {k:v for k,v in {
        "nii":          _extract_number(t, r"NET INTEREST INCOME|NII"),
        "nim":          _extract_pct(t,  r"NET INTEREST MARGIN|NIM"),
        "pat":          _extract_number(t, r"NET PROFIT|PROFIT AFTER TAX|PAT"),
        "pat_yoy":      _extract_growth(t, r"NET PROFIT|PAT|PROFIT"),
        "gnpa":         _extract_pct(t,  r"GROSS NPA|GNPA|GROSS NON.PERFORMING"),
        "nnpa":         _extract_pct(t,  r"NET NPA|NNPA|NET NON.PERFORMING"),
        "casa":         _extract_pct(t,  r"CASA RATIO|CASA"),
        "credit_growth":_extract_pct(t,  r"LOAN GROWTH|CREDIT GROWTH|ADVANCES GREW"),
        "eps":          _extract_number(t, r"BASIC EPS|EPS", 0.01, 5000),
    }.items() if v is not None}

def _extract_nbfc(t):
    return {k:v for k,v in {
        "aum":          _extract_number(t, r"ASSETS UNDER MANAGEMENT|AUM|LOAN BOOK|NET RECEIVABLE"),
        "aum_growth":   _extract_pct(t,  r"AUM GREW|LOAN BOOK GREW|PORTFOLIO GREW"),
        "pat":          _extract_number(t, r"NET PROFIT|PROFIT AFTER TAX|PAT"),
        "pat_yoy":      _extract_growth(t, r"NET PROFIT|PAT|PROFIT"),
        "nim":          _extract_pct(t,  r"NET INTEREST MARGIN|NIM|SPREAD"),
        "gnpa":         _extract_pct(t,  r"GROSS NPA|GNPA"),
        "eps":          _extract_number(t, r"BASIC EPS|EPS", 0.01, 5000),
    }.items() if v is not None}

def _extract_it(t):
    return {k:v for k,v in {
        "usd_revenue":  _extract_number(t, r"REVENUE IN USD|USD REVENUE", 0.01, 50000),
        "revenue_inr":  _extract_number(t, r"REVENUE|TOTAL INCOME"),
        "revenue_yoy":  _extract_growth(t, r"REVENUE|TOTAL INCOME"),
        "ebitda_margin":_extract_pct(t,  r"EBITDA MARGIN|OPERATING MARGIN"),
        "pat":          _extract_number(t, r"NET PROFIT|PROFIT AFTER TAX|PAT"),
        "pat_yoy":      _extract_growth(t, r"NET PROFIT|PAT|PROFIT"),
        "deal_tcv":     _extract_number(t, r"TCV|TOTAL CONTRACT VALUE|DEAL WINS"),
        "headcount":    _extract_number(t, r"EMPLOYEES|HEADCOUNT|WORKFORCE", 1000, 1000000),
        "eps":          _extract_number(t, r"BASIC EPS|EPS", 0.01, 5000),
    }.items() if v is not None}

def _extract_oil(t):
    return {k:v for k,v in {
        "revenue":      _extract_number(t, r"REVENUE|TOTAL INCOME|NET SALES"),
        "pat":          _extract_number(t, r"NET PROFIT|PROFIT AFTER TAX|PAT"),
        "pat_yoy":      _extract_growth(t, r"NET PROFIT|PAT|PROFIT"),
        "realisation":  _extract_number(t, r"NET REALI[SZ]ATION|REALI[SZ]ATION PER BARREL", 10, 200),
        "production":   _extract_number(t, r"PRODUCTION|CRUDE PRODUCTION", 0.01, 500),
        "dividend":     _extract_number(t, r"DIVIDEND(?:\s+OF)?", 0.1, 500),
    }.items() if v is not None}

def _extract_omc(t):
    return {k:v for k,v in {
        "revenue":      _extract_number(t, r"REVENUE|TOTAL INCOME|NET SALES"),
        "pat":          _extract_number(t, r"NET PROFIT|PROFIT AFTER TAX|PAT"),
        "pat_yoy":      _extract_growth(t, r"NET PROFIT|PAT|PROFIT"),
        "grm":          _extract_number(t, r"GROSS REFINING MARGIN|GRM", 0.1, 30),
        "marketing_margin": _extract_number(t, r"MARKETING MARGIN", -20, 20),
    }.items() if v is not None}

def fetch_metrics_from_web(ticker, company_name, stype="general"):
    """
    Falls back to web search when filing text doesn't contain P&L data.
    Uses sector-specific query terms for better results.
    """
    sector_terms = {
        "insurance_general": "GWP combined ratio PAT solvency",
        "insurance_life":    "net premium PAT VNB AUM persistency",
        "bank":              "NII NIM PAT GNPA NNPA CASA",
        "nbfc":              "AUM PAT NIM GNPA",
        "it":                "revenue USD growth EBITDA margin deal TCV",
        "oil":               "PAT realisation production barrels",
        "omc":               "PAT GRM marketing margin",
    }
    terms = sector_terms.get(stype, "revenue EBITDA PAT EPS")
    query = f"{company_name} Q4 FY26 quarterly results {terms} April 2026"

    news_urls = [
        f"https://economictimes.indiatimes.com/markets/stocks/results?q={requests.utils.quote(company_name)}",
        f"https://www.moneycontrol.com/stocks/marketstats/sym_map/{ticker}.html",
    ]

    for url in news_urls:
        try:
            r   = requests.get(url, headers={"User-Agent":"Mozilla/5.0 (Macintosh)"}, timeout=12)
            txt = BeautifulSoup(r.text, "lxml").get_text(separator=" ", strip=True)
            m   = extract_metrics(txt, company_name, ticker)
            if not any(m.values()):
                # Sector-specific extraction found nothing; try general extractor as fallback
                m = _extract_general(txt)
            if any(m.values()):
                log.debug(f"Web metrics found for {ticker} via {url}")
                return m
        except Exception as e:
            log.warning(f"Web fetch failed ({url}): {e}")

    # Last resort — Google search snippet
    try:
        gurl = f"https://www.google.com/search?q={requests.utils.quote(query)}&num=5"
        r    = requests.get(gurl, headers={"User-Agent":"Mozilla/5.0 (Macintosh)"}, timeout=12)
        txt  = BeautifulSoup(r.text, "lxml").get_text(separator=" ", strip=True)
        return extract_metrics(txt, company_name, ticker)
    except Exception as e:
        log.warning(f"Google fallback failed for {ticker}: {e}")
        return {}

def format_metrics_summary(ticker, company, metrics, subject, date_str):
    """Human-readable plain-text summary for email body."""
    stype = sector_type(ticker)
    lines = [f"{company} ({ticker}) — Q4 FY26 Results · {date_str}", f"Filing: {subject}", ""]

    def line(label, key, prefix="Rs.", suffix=" Cr", yoy_key=None, pct=False):
        if metrics.get(key):
            yoy = f"  |  YoY: +{metrics[yoy_key]}%" if yoy_key and metrics.get(yoy_key) else ""
            sfx = "%" if pct else suffix
            pre = "" if pct else prefix
            lines.append(f"  {label:<28} {pre}{metrics[key]}{sfx}{yoy}")

    if stype == "insurance_general":
        line("Gross Written Premium (GWP)", "gwp", yoy_key=None)
        line("Net Written Premium (NWP)",   "nwp")
        line("Net Profit (PAT)",            "pat", yoy_key="pat_yoy")
        line("Combined Ratio",              "combined_ratio", prefix="", suffix="%")
        line("Loss Ratio",                  "loss_ratio",     prefix="", suffix="%")
        line("Investment Income",           "investment_income")
        line("Solvency Ratio",              "solvency_ratio", prefix="", suffix="x")
        line("EPS",                         "eps", suffix="")
        if metrics.get("combined_ratio"):
            cr = float(metrics["combined_ratio"])
            lines.append(f"\n  Combined Ratio note: {'Below 100% = profitable underwriting ✓' if cr < 100 else 'Above 100% = underwriting loss (investment income covers gap)'}")
    elif stype == "bank":
        line("Net Interest Income (NII)",   "nii", yoy_key=None)
        line("Net Interest Margin (NIM)",   "nim", prefix="", suffix="%")
        line("Net Profit (PAT)",            "pat", yoy_key="pat_yoy")
        line("Gross NPA",                   "gnpa",         prefix="", suffix="%")
        line("Net NPA",                     "nnpa",         prefix="", suffix="%")
        line("CASA Ratio",                  "casa",         prefix="", suffix="%")
        line("Credit Growth",               "credit_growth",prefix="", suffix="%")
        line("EPS",                         "eps", suffix="")
    elif stype == "it":
        line("Revenue (USD Mn)",            "usd_revenue",  prefix="$", suffix=" Mn", yoy_key="revenue_yoy")
        line("Revenue (INR)",               "revenue_inr",  yoy_key="revenue_yoy")
        line("EBITDA Margin",               "ebitda_margin",prefix="", suffix="%")
        line("Net Profit (PAT)",            "pat", yoy_key="pat_yoy")
        line("Deal Wins (TCV)",             "deal_tcv")
        line("EPS",                         "eps", suffix="")
    else:
        line("Revenue",                     "revenue",  yoy_key="revenue_yoy")
        line("EBITDA",                      "ebitda")
        line("EBITDA Margin",               "ebitda_margin", prefix="", suffix="%")
        line("Net Profit (PAT)",            "pat", yoy_key="pat_yoy")
        line("EPS",                         "eps", suffix="")
        line("Dividend",                    "dividend", suffix="/share")

    if not any(metrics.values()):
        lines.append("  Metrics not auto-parsed — check BSE/NSE filing directly.")
    lines += ["", "Verify from official BSE/NSE announcement before acting."]
    return "\n".join(lines)


# ═════════════════════════════════════════════════════════════════════════════
#  NOTIFICATIONS
# ═════════════════════════════════════════════════════════════════════════════

def send_email(cfg, subject, body_text, body_html=None):
    """
    Sends email via SendGrid API (preferred) or Gmail SMTP fallback.
    SendGrid: free tier, 100 emails/day, just needs an API key.
    Sign up at sendgrid.com → Settings → API Keys → Create Key (Full Access).
    """
    ec = cfg["email"]

    # ── SendGrid path (recommended) ──────────────────────────────────────────
    if ec.get("sendgrid_api_key") and ec["sendgrid_api_key"] != "SG.your_key_here":
        try:
            resp = requests.post(
                "https://api.sendgrid.com/v3/mail/send",
                headers={
                    "Authorization": f"Bearer {ec['sendgrid_api_key']}",
                    "Content-Type":  "application/json"
                },
                json={
                    "personalizations": [{"to": [{"email": ec["recipient_email"]}]}],
                    "from":    {"email": ec["sender_email"], "name": "NewsImpact Monitor"},
                    "subject": subject,
                    "content": [
                        {"type": "text/plain", "value": body_text},
                        *([{"type": "text/html",  "value": body_html}] if body_html else [])
                    ]
                },
                timeout=15
            )
            if resp.status_code in (200, 202):
                log.info(f"✉ Email sent via SendGrid → {ec['recipient_email']}")
                return True
            else:
                log.error(f"SendGrid error {resp.status_code}: {resp.text}")
        except Exception as e:
            log.error(f"SendGrid failed: {e}")

    # ── Gmail SMTP fallback ───────────────────────────────────────────────────
    if ec.get("sender_password") and ec["sender_password"] != "YOUR_16_CHAR_APP_PASSWORD":
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"]    = ec["sender_email"]
            msg["To"]      = ec["recipient_email"]
            msg.attach(MIMEText(body_text, "plain"))
            if body_html:
                msg.attach(MIMEText(body_html, "html"))
            with smtplib.SMTP(ec.get("smtp_server","smtp.gmail.com"),
                              ec.get("smtp_port", 587)) as server:
                server.ehlo(); server.starttls()
                server.login(ec["sender_email"], ec["sender_password"])
                server.sendmail(ec["sender_email"], ec["recipient_email"], msg.as_string())
            log.info(f"✉ Email sent via Gmail → {ec['recipient_email']}")
            return True
        except Exception as e:
            log.error(f"Gmail SMTP failed: {e}")

    log.debug("No email provider configured — skipping.")
    return False

def build_ntfy_body(ticker, company, metrics, subject):
    """
    Builds a rich, sector-aware push notification body.
    Shows the metrics that actually matter for each sector type.
    All ASCII/UTF-8 safe (no emoji in headers — only in body via ntfy tags).
    """
    stype  = sector_type(ticker)
    lines  = []
    has_data = False

    def row(label, key, prefix="Rs.", suffix=" Cr", yoy_key=None):
        nonlocal has_data
        if metrics.get(key):
            has_data = True
            yoy = f"  (YoY: +{metrics[yoy_key]}%)" if yoy_key and metrics.get(yoy_key) else ""
            sfx = suffix if suffix else ""
            pre = "" if not prefix else prefix
            lines.append(f"{label:<30} {pre}{metrics[key]}{sfx}{yoy}")

    if stype == "insurance_general":
        row("Gross Written Premium",      "gwp")
        row("Net Written Premium",        "nwp")
        row("Net Profit (PAT)",           "pat",              yoy_key="pat_yoy")
        row("Combined Ratio",             "combined_ratio",   prefix="", suffix="%")
        row("  - Loss Ratio",             "loss_ratio",       prefix="", suffix="%")
        row("  - Expense Ratio",          "expense_ratio",    prefix="", suffix="%")
        row("Investment Income",          "investment_income")
        row("Solvency Ratio",             "solvency_ratio",   prefix="", suffix="x")
        row("EPS",                        "eps",              prefix="Rs.", suffix="")
        if metrics.get("combined_ratio"):
            cr = float(metrics["combined_ratio"])
            note = "Profitable underwriting" if cr < 100 else "Underwriting loss (inv. income offsets)"
            lines.append(f"  Combined Ratio note: {note}")

    elif stype == "bank":
        row("Net Interest Income (NII)",  "nii",              yoy_key=None)
        row("Net Interest Margin (NIM)",  "nim",              prefix="", suffix="%")
        row("Net Profit (PAT)",           "pat",              yoy_key="pat_yoy")
        row("Gross NPA",                  "gnpa",             prefix="", suffix="%")
        row("Net NPA",                    "nnpa",             prefix="", suffix="%")
        row("CASA Ratio",                 "casa",             prefix="", suffix="%")
        row("Credit Growth (YoY)",        "credit_growth",    prefix="", suffix="%")
        row("EPS",                        "eps",              prefix="Rs.", suffix="")

    elif stype in ("insurance_life",):
        row("Net Written Premium",        "nwp")
        row("Net Profit (PAT)",           "pat",              yoy_key="pat_yoy")
        row("AUM",                        "aum")
        row("Value of New Business (VNB)","vob")
        row("13th Month Persistency",     "persistency",      prefix="", suffix="%")
        row("Solvency Ratio",             "solvency",         prefix="", suffix="x")
        row("EPS",                        "eps",              prefix="Rs.", suffix="")

    elif stype == "it":
        row("Revenue (USD)",              "usd_revenue",      prefix="$", suffix=" Mn", yoy_key="revenue_yoy")
        row("Revenue (INR)",              "revenue_inr",      yoy_key="revenue_yoy")
        row("EBITDA Margin",              "ebitda_margin",    prefix="", suffix="%")
        row("Net Profit (PAT)",           "pat",              yoy_key="pat_yoy")
        row("Deal Wins (TCV)",            "deal_tcv")
        row("EPS",                        "eps",              prefix="Rs.", suffix="")

    else:   # general / oil / omc / default
        row("Revenue",                    "revenue",          yoy_key="revenue_yoy")
        row("EBITDA",                     "ebitda")
        row("EBITDA Margin",              "ebitda_margin",    prefix="", suffix="%")
        row("Net Profit (PAT)",           "pat",              yoy_key="pat_yoy")
        row("GRM (if OMC)",               "grm",              prefix="$", suffix="/bbl")
        row("EPS",                        "eps",              prefix="Rs.", suffix="")
        row("Dividend",                   "dividend",         prefix="Rs.", suffix="/share")

    # ── Verdict ───────────────────────────────────────────────────────────────
    verdict = []
    for key, thresholds, label in [
        ("pat_yoy",      [(25,"Strong PAT beat"),(10,"PAT growth solid"),(0,"PAT modest"),(None,"PAT declined -- watch")], ""),
        ("revenue_yoy",  [(15,"Revenue beat"),(7,"Revenue steady"),(0,"Revenue muted"),(None,"Revenue miss")], ""),
        ("combined_ratio",[(None,None)], ""),   # handled inline above
        ("ebitda_margin",[(22,"Margins healthy"),(17,"Margins stable"),(None,"Margin pressure")], ""),
        ("nim",          [(3.5,"NIM strong"),(3.0,"NIM stable"),(None,"NIM compressed")], ""),
    ]:
        val_str = metrics.get(key)
        if not val_str:
            continue
        try:
            val = float(val_str)
            for thresh, phrase in thresholds:
                if thresh is None or val >= thresh:
                    if phrase:
                        verdict.append(phrase)
                    break
        except ValueError:
            pass

    if not has_data:
        # Sector-specific extraction empty — try showing any general metrics we have
        general_fallback = {k: metrics.get(k) for k in
                            ("revenue","ebitda","ebitda_margin","pat","pat_yoy","eps","dividend")
                            if metrics.get(k)}
        if general_fallback:
            has_data = True
            lines.append("── General metrics (sector-specific data unavailable) ──")
            if general_fallback.get("revenue"):
                lines.append(f"{'Revenue':<30} Rs.{general_fallback['revenue']} Cr")
            if general_fallback.get("ebitda"):
                lines.append(f"{'EBITDA':<30} Rs.{general_fallback['ebitda']} Cr")
            if general_fallback.get("ebitda_margin"):
                lines.append(f"{'EBITDA Margin':<30} {general_fallback['ebitda_margin']}%")
            if general_fallback.get("pat"):
                yoy = f"  (YoY: +{general_fallback['pat_yoy']}%)" if general_fallback.get("pat_yoy") else ""
                lines.append(f"{'Net Profit (PAT)':<30} Rs.{general_fallback['pat']} Cr{yoy}")
            if general_fallback.get("eps"):
                lines.append(f"{'EPS':<30} Rs.{general_fallback['eps']}")
        else:
            lines.append("Metrics not auto-parsed from filing.")
            lines.append("Check BSE/NSE announcement directly for numbers.")

    if has_data:
        lines.append("")
        if verdict:
            lines.append("Verdict: " + ". ".join(dict.fromkeys(verdict)) + ".")

    lines.append("")
    lines.append("Source: BSE/NSE -- verify before acting.")
    return "\n".join(lines)


def send_ntfy(cfg, ticker, company, metrics, subject=""):
    """
    Sends a rich push notification via ntfy.sh.
    Free, no account needed. Install the ntfy app and subscribe to your topic.
    iOS:     https://apps.apple.com/us/app/ntfy/id1625396347
    Android: https://play.google.com/store/apps/details?id=io.heckel.ntfy
    """
    nc = cfg.get("ntfy", {})
    if not nc.get("enabled"):
        log.info("ntfy disabled — skipping push notification")
        return False
    try:
        url  = f"{nc.get('server', 'https://ntfy.sh')}/{nc['topic']}"
        body = build_ntfy_body(ticker, company, metrics, subject)
        resp = requests.post(
            url,
            data=body.encode("utf-8"),
            headers={
                "Title":    f"{ticker} Q4 FY26 Results",
                "Priority": nc.get("priority", "high"),
                "Tags":     "chart_with_upwards_trend,money_with_wings",
            },
            timeout=10
        )
        if resp.status_code == 200:
            log.info(f"ntfy push sent → topic: {nc['topic']}")
            return True
        else:
            log.error(f"ntfy error {resp.status_code}: {resp.text}")
    except Exception as e:
        log.error(f"ntfy send failed: {e}")
    return False

def send_sms_whatsapp(cfg, message):
    """
    Sends SMS via Twilio. Returns a short status string for terminal display.
    Handles Twilio 429 (daily limit) as a clean one-liner, not a stack dump.
    """
    tc = cfg.get("twilio", {})
    if not tc.get("enabled"):
        return "SMS disabled"
    try:
        from twilio.rest import Client
        client = Client(tc["account_sid"], tc["auth_token"])
        from_n = tc["from_number"]

        override = cfg.get("sms_override", [])
        numbers  = ([n for n in override if n] if override
                    else [n for n in (tc.get("to_numbers") or [tc.get("to_number")]) if n])

        sent, failed, limit = 0, 0, False
        for to_n in numbers:
            try:
                client.messages.create(body=message, from_=from_n, to=to_n)
                sent += 1
            except Exception as e:
                err = str(e)
                if "63038" in err or "50 daily" in err or "429" in err:
                    limit = True   # daily cap — expected, not an error
                else:
                    log.error(f"SMS failed for {to_n}: {e}")
                    failed += 1

        if limit and sent == 0:
            return "SMS daily limit (resets midnight)"
        if limit:
            return f"SMS {sent} sent | daily limit reached for remaining"
        if failed:
            return f"SMS {sent} sent | {failed} failed"
        return f"SMS sent to {sent} number(s)"

    except ImportError:
        log.warning("twilio not installed")
        return "SMS skipped (twilio not installed)"
    except Exception as e:
        log.error(f"Twilio init failed: {e}")
        return "SMS error"

def build_whatsapp_brief(ticker, company, metrics, bse_url):
    """
    Keeps SMS short to stay within Twilio trial limits.
    Full metrics are in the email.
    """
    return f"Results declared for {ticker} ({company}), check your email for details."

def build_email_html(ticker, company, metrics, summary_text, bse_url, filing_subject):
    """Builds a clean HTML email body."""
    rows = ""
    field_map = [
        ("Revenue", "revenue", "revenue_yoy"),
        ("EBITDA",  "ebitda",  "margin"),
        ("PAT",     "pat",     "pat_yoy"),
        ("EPS",     "eps",     None),
    ]
    for label, key, extra_key in field_map:
        val = metrics.get(key, "—")
        extra = (f" &nbsp;<span style='color:#888;font-size:12px'>"
                 f"{'YoY: +' if 'yoy' in (extra_key or '') else 'Margin: '}"
                 f"{metrics[extra_key]}{'%' if extra_key else ''}</span>"
                 if extra_key and metrics.get(extra_key) else "")
        suffix = " Cr" if key in ("revenue","ebitda","pat") and val != "—" else ""
        color  = "#4caf50" if val != "—" else "#666"
        rows += f"""<tr>
          <td style='padding:8px 14px;color:#999;font-size:13px;border-bottom:1px solid #1a2744'>{label}</td>
          <td style='padding:8px 14px;font-weight:700;font-size:14px;color:{color};border-bottom:1px solid #1a2744'>
            {'₹' if val != '—' and key != 'eps' else ''}{val}{suffix}{extra}
          </td>
        </tr>"""

    return f"""<!DOCTYPE html><html><body style='font-family:Segoe UI,sans-serif;background:#060b18;color:#dce6f0;margin:0;padding:24px'>
    <div style='max-width:600px;margin:0 auto'>
      <div style='background:#0e1a2f;border:1px solid #1e3057;border-radius:10px;overflow:hidden'>
        <div style='background:#2196f3;padding:16px 20px'>
          <div style='font-size:18px;font-weight:700;color:#fff'>📊 {company} ({ticker}) — Q4 FY26 Results</div>
          <div style='font-size:12px;color:rgba(255,255,255,.75);margin-top:3px'>{filing_subject}</div>
        </div>
        <div style='padding:20px'>
          <table style='width:100%;border-collapse:collapse'>{rows}</table>
          <div style='margin-top:16px;padding:12px 14px;background:#0b1628;border-radius:8px;font-size:13px;line-height:1.7;color:#90caf9'>
            <strong>Key Analysis:</strong><br>{summary_text.replace(chr(10),'<br>')}
          </div>
          <div style='margin-top:12px;font-size:11px;color:#5a7a9a;line-height:1.6'>
            ⚠ Metrics extracted via text parsing — verify from official BSE filing before acting.<br>
            <a href='{bse_url}' style='color:#2196f3'>View official BSE filing →</a>
          </div>
        </div>
      </div>
      <div style='text-align:center;font-size:11px;color:#5a7a9a;margin-top:12px'>
        NewsImpact Analyser · Results Monitor · Not investment advice
      </div>
    </div>
    </body></html>"""


# ═════════════════════════════════════════════════════════════════════════════
#  MAIN MONITOR LOOP
# ═════════════════════════════════════════════════════════════════════════════

def is_monitoring_time(cfg):
    """Returns True if current time is within configured monitoring window."""
    now = datetime.now()
    if cfg.get("monitor_weekdays") and now.weekday() >= 5:
        return False   # Weekend
    h = cfg["monitor_hours"]
    return h["start"] <= now.hour < h["end"]

def process_result(ann, cfg, seen, session):
    """
    Processes one result announcement: extract metrics, notify, mark seen.
    Prints exactly ONE line to terminal. Everything else goes to the log file.
    """
    ticker  = ann["symbol"]
    company = ann["companyName"]
    subject = ann["subject"]
    date_s  = datetime.now().strftime("%Y-%m-%d")   # normalised — must match run_check's seen_key
    url     = ann.get("url","")
    bse_code= ann.get("bse_code", BSE_CODE.get(ticker,""))
    bse_url = (f"https://www.bseindia.com/stock-share-price/{company.lower().replace(' ','-')}"
               f"/{ticker.lower()}/{bse_code}/corp-announcements/" if bse_code else url)

    log.info(f"Processing result: {ticker} — {subject}")

    # Extract metrics — filing text first, then web fallback
    filing_text = fetch_announcement_text(session, url, ann.get("source","BSE")) if url else ""
    metrics     = extract_metrics(filing_text, company, ticker)
    if not any(metrics.values()):
        log.info(f"Text parsing empty for {ticker} — trying web search")
        metrics = fetch_metrics_from_web(ticker, company, sector_type(ticker))

    summary   = format_metrics_summary(ticker, company, metrics, subject, date_s)
    brief_sms = f"Results declared for {ticker} ({company}), check your phone for details."
    html_body = build_email_html(ticker, company, metrics, summary, bse_url, subject)

    # Send notifications
    ntfy_ok  = send_ntfy(cfg, ticker, company, metrics, subject)
    sms_stat = send_sms_whatsapp(cfg, brief_sms)
    send_email(cfg, f"{ticker} Q4 FY26 Results — {date_s}", summary, html_body)

    # Mark as seen (must use same normalised key as run_check checks)
    seen[f"{ticker}_{date_s}"] = {
        "company": company, "date": date_s,
        "notified_at": datetime.now().isoformat(),
        "metrics": metrics
    }
    save_seen(seen)

    # ── Single terminal line ──────────────────────────────────────────────────
    ntfy_tag = "ntfy ✓" if ntfy_ok else "ntfy ✗"
    _out(f"RESULT  {ticker} ({company}) | {ntfy_tag} | {sms_stat}")

def run_check(cfg, seen, session, today_calendar=None):
    """
    Single check cycle.  Returns list of tickers notified this cycle.

    Filtering (applied in order):
      1. Subject must contain 'result' or 'financial' — real earnings filing only
      2. seen_results.json — never re-fire a ticker already notified today
      3. Watchlist:
           watch_all=False → only priority_tickers (safe, explicit)
           watch_all=True  → only today_calendar companies (if calendar fetched);
                             falls back to priority_tickers if calendar empty
      4. Calendar gate (watch_all=False):
           If BSE calendar IS available, skip priority tickers not on it today
           → prevents stale yesterday-filed announcements from re-triggering
           If BSE calendar unavailable, skip this gate
    """
    watch_all = cfg.get("watch_all", False)
    priority  = set(cfg.get("priority_tickers", cfg.get("watched_tickers", [])))
    date_s    = datetime.now().strftime("%Y-%m-%d")

    # Determine effective watchlist — never None (always bounded)
    if watch_all:
        if today_calendar:
            watchlist = today_calendar          # calendar companies only
        elif priority:
            watchlist = priority                # safe fallback
            log.warning("BSE calendar unavailable — falling back to priority_tickers in watch_all mode")
        else:
            watchlist = set()                   # nothing to watch
    else:
        watchlist = priority                    # explicit list only

    notified = []
    for ann in fetch_nse_results(session) + fetch_bse_results(session):
        ticker   = ann["symbol"]
        seen_key = f"{ticker}_{date_s}"
        subject  = ann["subject"].lower()

        if "result" not in subject and "financial" not in subject:
            continue
        if seen_key in seen:
            continue
        if ticker not in watchlist:
            continue
        # Calendar gate (priority mode only): skip tickers not scheduled today
        if not watch_all and today_calendar and ticker not in today_calendar:
            log.info(f"Skipping {ticker} — not on today's BSE calendar")
            continue

        cfg["ntfy"]["priority"] = "urgent" if ticker in priority else "default"
        process_result(ann, cfg, seen, session)
        notified.append(ticker)

    cfg["ntfy"]["priority"] = "high"
    return notified

def main():
    cfg  = load_config()
    seen = load_seen()

    # Warm up NSE session (NSE requires a cookie from the homepage)
    session = requests.Session()
    try:
        session.get("https://www.nseindia.com", headers=NSE_HEADERS, timeout=10)
    except Exception:
        pass

    interval = cfg.get("check_interval_minutes", 5)
    priority = cfg.get("priority_tickers", cfg.get("watched_tickers", []))
    watch_all = cfg.get("watch_all", False)
    h = cfg["monitor_hours"]
    override = cfg.get("sms_override", [])
    phones   = ([n for n in override if n] if override
                else [n for n in (cfg["twilio"].get("to_numbers") or [cfg["twilio"].get("to_number")]) if n])

    # ── Startup banner ────────────────────────────────────────────────────────
    _out("=" * 55)
    _out(f"Results Monitor  |  check every {interval} min  |  "
         f"{h['start']}:00 – {h['end']}:00")
    _out(f"Watching: {', '.join(priority) if priority else '(BSE calendar auto-fill)'}")
    _out(f"Phone:    {', '.join(phones)}")
    _out("=" * 55)

    calendar_date  = None
    today_calendar = set()

    while True:
        try:
            if is_monitoring_time(cfg):
                today_str = datetime.now().strftime("%Y-%m-%d")

                # Refresh BSE calendar once per calendar day
                if calendar_date != today_str:
                    today_calendar = fetch_bse_today_calendar()
                    calendar_date  = today_str
                    if not watch_all and today_calendar:
                        in_cal  = [t for t in priority if t in today_calendar]
                        out_cal = [t for t in priority if t not in today_calendar]
                        if in_cal:
                            _out(f"Calendar: {', '.join(in_cal)} scheduled to report today ✓")
                        if out_cal:
                            _out(f"Calendar: {', '.join(out_cal)} not on today's schedule "
                                 f"(will still watch)")

                notified = run_check(cfg, seen, session, today_calendar)
                if not notified:
                    # One terse line every check so you can see it's alive
                    _out(f"No results yet  |  watching {', '.join(priority) or 'calendar'}")

            else:
                _out(f"Outside hours ({h['start']}:00–{h['end']}:00) — sleeping")

        except KeyboardInterrupt:
            _out("Stopped.")
            break
        except Exception as e:
            log.error(f"Unexpected error: {e}", exc_info=True)
            _out(f"ERROR: {e}")

        time.sleep(interval * 60)

if __name__ == "__main__":
    # Quick one-shot check if called with --once
    if "--once" in sys.argv:
        cfg  = load_config()
        seen = load_seen()
        s    = requests.Session()
        try: s.get("https://www.nseindia.com", headers=NSE_HEADERS, timeout=10)
        except: pass
        cal = fetch_bse_today_calendar()
        run_check(cfg, seen, s, cal)
    else:
        main()
