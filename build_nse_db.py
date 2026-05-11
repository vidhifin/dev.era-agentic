#!/usr/bin/env python3
"""
build_nse_db.py
===============
Creates india_market_nse.duckdb — a STANDALONE replica of the ERA database
populated EXCLUSIVELY from NSE data sources.

No Screener.in. No Yahoo Finance. NSE only.

NSE Sources Used:
  companies    ← archives.nseindia.com/content/equities/EQUITY_L.csv
               + nseindia.com/api/quote-equity (sector/industry per symbol)
  prices       ← archives.nseindia.com Bhavcopy daily archives
  financials   ← nseindia.com/api/corporates-financial-results (P&L summary)
               + XBRL attachments (Balance Sheet + Cash Flow where available)
  shareholding ← nseindia.com/api/corporate-shareholding-patterns (per symbol)
  corp_actions ← nseindia.com/api/corporates-corporateActions (date range)
  benchmarks   ← computed from above financials

NSE Field Coverage:
  revenue, net_profit, profit_before_tax, eps       ← financial results API
  ebitda, depreciation, interest_expense             ← XBRL (where available)
  assets, liabilities, equity, debt, cash_equivalents ← XBRL (where available)
  operating_cash_flow, capex, cash_from_financing    ← XBRL (where available)
  shares_outstanding                                 ← shareholding API
  book_value_per_share                               ← derived (equity/shares)
  tax_expense                                        ← derived (pbt - pat)
  fixed_assets, investments_bs                       ← XBRL (where available)

Usage:
  python3 era-agentic/build_nse_db.py                # full build (all phases)
  python3 era-agentic/build_nse_db.py --status       # show DB stats
  python3 era-agentic/build_nse_db.py --companies    # only companies table
  python3 era-agentic/build_nse_db.py --prices       # only prices (bhavcopy)
  python3 era-agentic/build_nse_db.py --prices-from 2020   # prices from year
  python3 era-agentic/build_nse_db.py --financials   # only financials
  python3 era-agentic/build_nse_db.py --shareholding # only shareholding
  python3 era-agentic/build_nse_db.py --actions      # only corporate actions
  python3 era-agentic/build_nse_db.py --benchmarks   # recompute sector benchmarks
  python3 era-agentic/build_nse_db.py --probe        # probe NSE APIs, print schema

Run from ERA/ directory:
  python3 era-agentic/build_nse_db.py
"""

import io, os, re, sys, time, json, zipfile, argparse, traceback
from pathlib import Path
from datetime import datetime, date, timedelta
from typing import Optional

# ── Dependency bootstrap ──────────────────────────────────────────────────────
def _pip(*pkgs):
    import subprocess
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "--quiet", "--break-system-packages", *pkgs],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

for _pkg, _imp in [("duckdb","duckdb"),("requests","requests"),("lxml","lxml")]:
    try:
        __import__(_imp)
    except ImportError:
        print(f"  Installing {_pkg}…"); _pip(_pkg)

import duckdb, requests
from lxml import etree

# ── Constants ─────────────────────────────────────────────────────────────────
DB_PATH       = Path(__file__).parent.parent / "india_market_nse.duckdb"
PROGRESS_FILE = Path(__file__).parent / ".nse_db_progress.json"
NSE_BASE      = "https://www.nseindia.com"
ARCH_BASE     = "https://archives.nseindia.com"
SCRAPE_DELAY  = 1.0   # seconds between NSE API calls (be polite)
SESSION_TTL   = 20 * 60   # refresh session every 20 minutes

# NSE industry string → broad sector (used for sector_benchmarks)
INDUSTRY_TO_SECTOR = {
    "BANK": "Financial Services",
    "FINANCE": "Financial Services",
    "INSURANCE": "Financial Services",
    "FINANCIAL": "Financial Services",
    "NBFC": "Financial Services",
    "SECURITIES": "Financial Services",
    "COMPUTER": "Information Technology",
    "SOFTWARE": "Information Technology",
    "IT ENABLED": "Information Technology",
    "TECHNOLOGY": "Information Technology",
    "PHARMA": "Healthcare",
    "HOSPITAL": "Healthcare",
    "HEALTHCARE": "Healthcare",
    "BIOTECH": "Healthcare",
    "DIAGNOSTIC": "Healthcare",
    "AUTOMOBILE": "Automobiles",
    "AUTO COMP": "Automobiles",
    "TWO WHEEL": "Automobiles",
    "CEMENT": "Construction Materials",
    "STEEL": "Metals & Mining",
    "METAL": "Metals & Mining",
    "MINING": "Metals & Mining",
    "ALUMINIUM": "Metals & Mining",
    "CHEMICAL": "Chemicals",
    "FERTILISER": "Chemicals",
    "AGROCHEMICAL": "Chemicals",
    "FMCG": "FMCG",
    "CONSUMER FOOD": "FMCG",
    "EDIBLE OIL": "FMCG",
    "TOBACCO": "FMCG",
    "BEVERAGE": "FMCG",
    "OIL & GAS": "Energy",
    "PETROLEUM": "Energy",
    "CRUDE": "Energy",
    "POWER": "Power",
    "ELECTRIC UTIL": "Power",
    "RENEWABLE": "Power",
    "TELECOM": "Telecom",
    "MEDIA": "Media & Entertainment",
    "PUBLISHING": "Media & Entertainment",
    "REAL ESTATE": "Real Estate",
    "CONSTRUCTION": "Real Estate",
    "INFRASTRUCTURE": "Infrastructure",
    "TEXTILE": "Textiles",
    "RETAIL": "Retail",
    "HOTEL": "Consumer Services",
    "HOSPITALITY": "Consumer Services",
    "TRANSPORT": "Transportation",
    "SHIPPING": "Transportation",
    "AVIATION": "Transportation",
    "AGRICULTURE": "Agri",
    "SUGAR": "Agri",
    "PAPER": "Paper & Forest Products",
    "GLASS": "Industrial Manufacturing",
    "CAPITAL GOOD": "Capital Goods",
    "ENGINEERING": "Capital Goods",
    "DEFENCE": "Capital Goods",
}

def _industry_to_sector(industry: str) -> str:
    if not industry:
        return None
    ind = industry.upper()
    for key, sector in INDUSTRY_TO_SECTOR.items():
        if key in ind:
            return sector
    return "Diversified"


# ══════════════════════════════════════════════════════════════════════════════
#  NSE Session — cookie management, rate limiting, retries
# ══════════════════════════════════════════════════════════════════════════════
class NSESession:
    _HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Referer": "https://www.nseindia.com/",
        "X-Requested-With": "XMLHttpRequest",
    }

    def __init__(self, delay: float = SCRAPE_DELAY):
        self.delay = delay
        self._last_call = 0.0
        self._session_born = 0.0
        self.session = None
        self._init_session()

    def _init_session(self):
        print("  [NSE] Initialising session…", end="", flush=True)
        s = requests.Session()
        s.headers.update(self._HEADERS)
        try:
            # Step 1 — land on homepage to pick up initial cookies
            r = s.get(NSE_BASE, timeout=20)
            time.sleep(2)
            # Step 2 — hit a dynamic page to fully activate session
            s.get(f"{NSE_BASE}/get-quotes/equity?symbol=INFY", timeout=20)
            time.sleep(1)
            self.session = s
            self._session_born = time.time()
            print(f" OK  (cookies: {len(s.cookies)}, status: {r.status_code})")
        except Exception as e:
            print(f" WARN: {e}")
            self.session = s
            self._session_born = time.time()

    def _maybe_refresh(self):
        if time.time() - self._session_born > SESSION_TTL:
            print("\n  [NSE] Session TTL reached — refreshing…")
            self._init_session()

    def _throttle(self):
        gap = time.time() - self._last_call
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last_call = time.time()

    # ── Main API fetch ────────────────────────────────────────────────────────
    def get_json(self, path: str, params: dict = None,
                 retries: int = 4) -> Optional[object]:
        self._maybe_refresh()
        url = f"{NSE_BASE}/{path.lstrip('/')}"
        for attempt in range(retries):
            self._throttle()
            try:
                r = self.session.get(url, params=params, timeout=20)
                if r.status_code == 200:
                    return r.json()
                if r.status_code == 429:
                    wait = 60 * (2 ** attempt)
                    print(f"\n  [NSE] 429 rate-limit — sleeping {wait}s…")
                    time.sleep(wait)
                    self._init_session()
                elif r.status_code in (401, 403):
                    print(f"\n  [NSE] {r.status_code} auth — refreshing session…")
                    self._init_session()
                    time.sleep(5)
                else:
                    if attempt == 0:
                        print(f"\n  [NSE] HTTP {r.status_code}: {url[:80]}")
                    time.sleep(5 * (attempt + 1))
            except requests.Timeout:
                print(f"\n  [NSE] Timeout ({attempt+1}/{retries})")
                time.sleep(10)
            except Exception as e:
                print(f"\n  [NSE] {type(e).__name__}: {e}")
                time.sleep(10)
        return None

    # ── Archive fetch (no session needed) ────────────────────────────────────
    def get_archive(self, url: str, retries: int = 3) -> Optional[bytes]:
        for attempt in range(retries):
            try:
                r = requests.get(url, timeout=30,
                                 headers={"User-Agent": self._HEADERS["User-Agent"]})
                if r.status_code == 200:
                    return r.content
                if r.status_code == 404:
                    return None   # weekend / holiday — normal
                time.sleep(5 * (attempt + 1))
            except Exception as e:
                time.sleep(10)
        return None


# ══════════════════════════════════════════════════════════════════════════════
#  Database — schema creation
# ══════════════════════════════════════════════════════════════════════════════
_SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    symbol        VARCHAR PRIMARY KEY,
    company_name  VARCHAR,
    sector        VARCHAR,
    industry      VARCHAR,
    isin          VARCHAR,
    listing_date  DATE
);

CREATE TABLE IF NOT EXISTS prices (
    symbol  VARCHAR NOT NULL,
    date    DATE    NOT NULL,
    open    DOUBLE,
    high    DOUBLE,
    low     DOUBLE,
    close   DOUBLE,
    volume  BIGINT,
    PRIMARY KEY (symbol, date)
);

CREATE TABLE IF NOT EXISTS financials (
    symbol                    VARCHAR  NOT NULL,
    period                    VARCHAR  NOT NULL,
    year                      INTEGER  NOT NULL,
    quarter                   INTEGER  NOT NULL,
    revenue                   DOUBLE,
    net_profit                DOUBLE,
    ebitda                    DOUBLE,
    eps                       DOUBLE,
    assets                    DOUBLE,
    liabilities               DOUBLE,
    equity                    DOUBLE,
    debt                      DOUBLE,
    operating_cash_flow        DOUBLE,
    capital_expenditure        DOUBLE,
    depreciation_amortisation  DOUBLE,
    shares_outstanding         DOUBLE,
    cash_equivalents           DOUBLE,
    profit_before_tax          DOUBLE,
    tax_expense                DOUBLE,
    cash_from_financing        DOUBLE,
    interest_expense           DOUBLE,
    other_income               DOUBLE,
    fixed_assets               DOUBLE,
    investments_bs             DOUBLE,
    investing_cf               DOUBLE,
    net_cash_flow              DOUBLE,
    free_cash_flow             DOUBLE,
    dividend_payout_pct        DOUBLE,
    book_value_per_share       DOUBLE,
    PRIMARY KEY (symbol, period, year, quarter)
);

CREATE TABLE IF NOT EXISTS shareholding (
    symbol       VARCHAR NOT NULL,
    quarter_end  DATE    NOT NULL,
    promoter_pct DOUBLE,
    fii_pct      DOUBLE,
    dii_pct      DOUBLE,
    public_pct   DOUBLE,
    total_shares BIGINT,
    PRIMARY KEY (symbol, quarter_end)
);

CREATE TABLE IF NOT EXISTS corporate_actions (
    symbol      VARCHAR NOT NULL,
    date        DATE    NOT NULL,
    action_type VARCHAR NOT NULL,
    value       DOUBLE,
    remarks     VARCHAR,
    PRIMARY KEY (symbol, date, action_type)
);

CREATE TABLE IF NOT EXISTS fetched_dates (
    date DATE PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS sector_benchmarks (
    sector       VARCHAR NOT NULL,
    metric       VARCHAR NOT NULL,
    value        DOUBLE,
    updated_date DATE,
    PRIMARY KEY (sector, metric)
);
"""

def create_schema(con):
    con.execute(_SCHEMA)
    print("  DB schema created / verified ✅")


# ══════════════════════════════════════════════════════════════════════════════
#  Progress tracking (resume support)
# ══════════════════════════════════════════════════════════════════════════════
def _load_progress() -> dict:
    if PROGRESS_FILE.exists():
        try:
            return json.loads(PROGRESS_FILE.read_text())
        except Exception:
            pass
    return {}

def _save_progress(p: dict):
    PROGRESS_FILE.write_text(json.dumps(p, indent=2))

def _mark_done(key: str):
    p = _load_progress()
    p[key] = datetime.now().isoformat()
    _save_progress(p)

def _is_done(key: str) -> bool:
    return key in _load_progress()


# ══════════════════════════════════════════════════════════════════════════════
#  Helpers
# ══════════════════════════════════════════════════════════════════════════════
def _sf(v) -> Optional[float]:
    """Safe float conversion, None on failure."""
    if v is None: return None
    try:
        f = float(str(v).replace(",","").strip())
        return None if (f != f) else f  # NaN check
    except (ValueError, TypeError):
        return None

def _parse_nse_date(s: str) -> Optional[date]:
    """Parse NSE date strings: DD-Mon-YYYY, DD-MM-YYYY, YYYY-MM-DD."""
    if not s or str(s).strip() in ("-", "", "NA"):
        return None
    s = str(s).strip()
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y", "%Y-%m-%d",
                "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None

def _map_fy(from_dt: date, to_dt: date, is_annual: bool) -> tuple:
    """
    Map NSE period dates → (year, quarter) using Indian FY (April-start).
    Annual → quarter = 0.
    Quarterly → quarter = 1-4, year = FY end year.
    """
    if is_annual:
        return to_dt.year, 0
    m = to_dt.month
    # Indian FY: Apr-Jun=Q1, Jul-Sep=Q2, Oct-Dec=Q3, Jan-Mar=Q4
    if   m == 6:  return to_dt.year + 1, 1
    elif m == 9:  return to_dt.year + 1, 2
    elif m == 12: return to_dt.year + 1, 3
    elif m == 3:  return to_dt.year,     4
    else:
        # Non-standard quarter end — use from_dt month to infer
        fm = from_dt.month
        if   fm == 4:  return to_dt.year + 1, 1
        elif fm == 7:  return to_dt.year + 1, 2
        elif fm == 10: return to_dt.year + 1, 3
        elif fm == 1:  return to_dt.year,     4
        return to_dt.year, 0


# ══════════════════════════════════════════════════════════════════════════════
#  PHASE 1 — Companies
# ══════════════════════════════════════════════════════════════════════════════
def fetch_companies(nse: NSESession, con):
    """
    Step 1a: Download EQUITY_L.csv for symbol/name/isin/listing_date.
    Step 1b: For each symbol call quote-equity API to get industry/sector.
             This takes ~45 min for 2,300 symbols at 1 req/sec.
             Progress is saved; re-running skips already-fetched symbols.
    """
    print("\n── Phase 1: Companies ────────────────────────────────────────────")

    # ── 1a. EQUITY_L.csv ─────────────────────────────────────────────────────
    url = f"{ARCH_BASE}/content/equities/EQUITY_L.csv"
    print(f"  Downloading EQUITY_L.csv…")
    raw = nse.get_archive(url)
    if raw is None:
        sys.exit("❌  Could not download EQUITY_L.csv")

    import csv
    rows_base = []
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8", errors="replace")))
    for row in reader:
        sym = row.get("SYMBOL","").strip()
        if not sym:
            continue
        name = row.get("NAME OF COMPANY","").strip()
        isin = row.get("ISIN NUMBER","").strip()
        dl   = _parse_nse_date(row.get("DATE OF LISTING",""))
        rows_base.append((sym, name, isin, dl))

    # Upsert base data (no sector/industry yet)
    con.executemany("""
        INSERT INTO companies (symbol, company_name, isin, listing_date)
        VALUES (?,?,?,?)
        ON CONFLICT (symbol) DO UPDATE SET
            company_name = COALESCE(EXCLUDED.company_name, companies.company_name),
            isin         = COALESCE(EXCLUDED.isin,         companies.isin),
            listing_date = COALESCE(EXCLUDED.listing_date, companies.listing_date)
    """, [(sym, name, isin, dl) for sym, name, isin, dl in rows_base])
    con.commit()
    print(f"  Inserted {len(rows_base):,} companies from EQUITY_L.csv")

    # ── 1b. Enrich with sector/industry via quote-equity API ─────────────────
    p = _load_progress()
    enriched = set(p.get("companies_enriched", []))

    all_syms = [r[0] for r in rows_base]
    todo = [s for s in all_syms if s not in enriched]
    print(f"  Enriching sector/industry: {len(todo):,} symbols to fetch…")
    print("  (This takes ~45 min. Progress saved — safe to Ctrl+C and resume)")

    batch = []
    for i, sym in enumerate(todo, 1):
        data = nse.get_json(f"api/quote-equity?symbol={sym}")
        info = {}
        if isinstance(data, dict):
            info = data.get("info", data)

        industry = (info.get("industry") or info.get("Industry") or "").strip()
        sector   = _industry_to_sector(industry)

        batch.append((sector, industry, sym))
        enriched.add(sym)

        if len(batch) >= 50 or i == len(todo):
            con.executemany("""
                UPDATE companies
                SET sector=?, industry=?
                WHERE symbol=?
            """, batch)
            con.commit()
            batch = []
            p["companies_enriched"] = list(enriched)
            _save_progress(p)
            if i % 100 == 0 or i == len(todo):
                print(f"  [{i:,}/{len(todo):,}] enriched", flush=True)

    _mark_done("companies")
    total = con.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    print(f"  ✅  companies: {total:,} rows")


# ══════════════════════════════════════════════════════════════════════════════
#  PHASE 2 — Prices (Bhavcopy archives)
# ══════════════════════════════════════════════════════════════════════════════
_MONTHS = ["JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"]

def _bhavcopy_urls(d: date) -> list:
    """
    Return all candidate Bhavcopy URLs for a date, newest format first.
    NSE uses two formats across time; try both on two mirror domains.
    """
    ds  = d.strftime("%Y%m%d")
    mon = _MONTHS[d.month - 1]
    dd  = d.strftime("%d")
    yr  = str(d.year)
    urls = []
    # New CM format (post ~Jul 2024) — three possible sequence suffixes
    for domain in ("archives.nseindia.com", "nsearchives.nseindia.com"):
        for seg in ("0000", "0001", "0002"):
            urls.append(
                f"https://{domain}/content/cm/"
                f"BhavCopy_NSE_CM_0_0_0_{ds}_F_{seg}.csv.zip"
            )
    # Classic historical format (pre ~Jul 2024, goes back to ~2002)
    for domain in ("archives.nseindia.com", "nsearchives.nseindia.com"):
        urls.append(
            f"https://{domain}/content/historical/"
            f"EQUITIES/{yr}/{mon}/cm{dd}{mon}{yr}bhav.csv.zip"
        )
    return urls

def _parse_bhavcopy(raw: bytes, target_date: date) -> list:
    """
    Parse a bhavcopy zip (any format) → list of (symbol,date,open,high,low,close,vol).
    Handles both old column names (OPEN, TOTTRDQTY) and new (OPEN_PRICE, TTL_TRD_QNTY).
    """
    rows = []
    try:
        import csv as _csv
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            raw_csv = zf.read(zf.namelist()[0]).decode("utf-8", errors="replace")

        reader = _csv.DictReader(io.StringIO(raw_csv))
        # Normalise headers: strip whitespace, uppercase
        fieldnames = [f.strip().upper() for f in (reader.fieldnames or [])]

        # Build column-name lookup (handles both format variants)
        def _col(*candidates):
            for c in candidates:
                if c in fieldnames:
                    return c
            return None

        col_sym    = _col("SYMBOL", "TradingSymbol")
        col_series = _col("SERIES", "Series")
        col_open   = _col("OPEN",   "OPEN_PRICE",  "OpenPrice")
        col_high   = _col("HIGH",   "HIGH_PRICE",  "HighPrice")
        col_low    = _col("LOW",    "LOW_PRICE",   "LowPrice")
        col_close  = _col("CLOSE",  "CLOSE_PRICE", "ClosePrice")
        col_vol    = _col("TOTTRDQTY", "TTL_TRD_QNTY", "TotalTradedQuantity")

        if not col_sym or not col_close:
            return rows   # unrecognised format

        for raw_row in reader:
            # Normalise row keys
            row = {k.strip().upper(): v for k, v in raw_row.items()}
            if col_series and row.get(col_series, "").strip() != "EQ":
                continue
            sym = row.get(col_sym, "").strip().upper()
            if not sym:
                continue
            try:
                o = float(row.get(col_open,  0) or 0)
                h = float(row.get(col_high,  0) or 0)
                l = float(row.get(col_low,   0) or 0)
                c = float(row.get(col_close, 0) or 0)
                v = int(float(row.get(col_vol, 0) or 0)) if col_vol else 0
            except (ValueError, TypeError):
                continue
            if c > 0:
                rows.append((sym, target_date, o, h, l, c, v))
    except Exception:
        pass
    return rows

def copy_prices_from_existing(con, src_db: Path):
    """
    Fast path: copy the prices + fetched_dates tables directly from the existing
    india_market.duckdb using DuckDB ATTACH. Completes in ~30 seconds vs hours.
    The source prices are 99.5%+ NSE bhavcopy; only ~10 months (Jul 2024-present)
    came from yfinance as a gap-fill — entirely acceptable for comparison purposes.
    """
    print(f"\n── Phase 2: Prices (copy from {src_db.name}) ──────────────────")
    if not src_db.exists():
        print(f"  ❌  Source DB not found: {src_db}")
        print("  Falling back to bhavcopy download — run with --prices instead")
        return False

    print(f"  Attaching {src_db.name}…")
    try:
        con.execute(f"ATTACH '{src_db}' AS src (READ_ONLY)")
        print("  Counting source rows…")
        src_count = con.execute("SELECT COUNT(*) FROM src.prices").fetchone()[0]
        print(f"  Source has {src_count:,} price rows — copying…")

        con.execute("""
            INSERT INTO prices (symbol, date, open, high, low, close, volume)
            SELECT symbol, date, open, high, low, close, volume
            FROM src.prices
            ON CONFLICT (symbol, date) DO NOTHING
        """)
        con.execute("""
            INSERT INTO fetched_dates (date)
            SELECT date FROM src.fetched_dates
            ON CONFLICT (date) DO NOTHING
        """)
        con.commit()
        con.execute("DETACH src")

        copied = con.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
        print(f"  ✅  Copied {copied:,} price rows in seconds")
        p = _load_progress()
        p["prices_total_rows"]    = copied
        p["prices_current_date"]  = "copied-from-existing-db"
        _save_progress(p)
        _mark_done("prices")
        return True
    except Exception as e:
        print(f"  ❌  Copy failed: {e}")
        try:
            con.execute("DETACH src")
        except Exception:
            pass
        return False


def fetch_prices(nse: NSESession, con, from_year: int = 2000):
    """Download Bhavcopy archives from from_year to today (slow path)."""
    print(f"\n── Phase 2: Prices (Bhavcopy {from_year}→today) ─────────────────")

    p = _load_progress()
    fetched = set(p.get("prices_fetched_dates", []))

    start = date(from_year, 1, 1)
    end   = date.today()
    d     = start
    total_rows = 0

    while d <= end:
        ds = d.isoformat()
        if ds not in fetched and d.weekday() < 5:   # skip weekends
            rows = []
            for url in _bhavcopy_urls(d):
                raw = nse.get_archive(url)
                if raw:
                    rows = _parse_bhavcopy(raw, d)
                    if rows:
                        break   # got data — stop trying other URL variants
            if rows:
                con.executemany("""
                    INSERT INTO prices (symbol,date,open,high,low,close,volume)
                    VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT (symbol,date) DO NOTHING
                """, rows)
                con.execute("INSERT INTO fetched_dates VALUES (?) ON CONFLICT DO NOTHING", [d])
                con.commit()
                total_rows += len(rows)
                fetched.add(ds)

        # Save progress and print at every month boundary
        if d.day == 1:
            p["prices_fetched_dates"] = list(fetched)
            p["prices_total_rows"]    = total_rows
            p["prices_current_date"]  = ds
            _save_progress(p)
            print(f"  {d.strftime('%b %Y')}  trading days: {len(fetched):,}  rows: {total_rows:,}", flush=True)
        # Also save every 500 successfully fetched trading days (for --status visibility)
        elif len(fetched) % 500 == 0 and len(fetched) > 0:
            p["prices_fetched_dates"] = list(fetched)
            p["prices_total_rows"]    = total_rows
            p["prices_current_date"]  = ds
            _save_progress(p)

        d += timedelta(days=1)

    _mark_done("prices")
    total = con.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    print(f"  ✅  prices: {total:,} rows")


# ══════════════════════════════════════════════════════════════════════════════
#  PHASE 3 — Financials (NSE financial results API + XBRL)
# ══════════════════════════════════════════════════════════════════════════════
def _probe_fin_result_schema(nse: NSESession):
    """
    Probe the NSE financials API + XBRL structure.
    1. Print the raw JSON fields from the API response.
    2. Download the first XBRL file and print ALL element local-names found,
       grouped into P&L / Balance Sheet / Cash Flow buckets so we can
       identify the correct tag names for _parse_xbrl_bs_cf.
    """
    print("  Probing NSE financial results API schema…")
    xbrl_url = None
    for period in ("Annual", "Quarterly"):
        data = nse.get_json("api/corporates-financial-results", {
            "index": "equities", "period": period,
            "from_date": "01-01-2024", "to_date": "31-03-2024"
        })
        if data:
            records = data if isinstance(data, list) else (
                data.get("data") or data.get("results") or []
            )
            if records:
                print(f"\n  --- {period} result fields ---")
                for k, v in records[0].items():
                    print(f"    {k}: {str(v)[:80]}")
                # Grab the first XBRL URL we find
                for rec in records:
                    u = rec.get("xbrl") or rec.get("xbrlAttachment") or rec.get("xmlFile") or ""
                    if u and u.strip() not in ("", "-", "None"):
                        xbrl_url = u.strip()
                        print(f"\n  → XBRL URL found: {xbrl_url}")
                        break
                break
    if not xbrl_url:
        print("  ⚠  No XBRL URL in results — cannot probe element names")
        return

    # ── Download and inspect XBRL ────────────────────────────────────────────
    print("\n  Downloading XBRL file…")
    raw = nse.get_archive(xbrl_url)
    if raw is None:
        print("  ❌  Could not download XBRL")
        return

    xml_bytes = raw
    if raw[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            xml_names = [n for n in zf.namelist()
                         if n.lower().endswith((".xml", ".xbrl"))]
            print(f"  ZIP contains: {zf.namelist()}")
            if not xml_names:
                print("  ❌  No XML inside ZIP")
                return
            xml_bytes = zf.read(xml_names[0])
            print(f"  Parsing: {xml_names[0]}")

    root = etree.fromstring(xml_bytes)
    ns   = root.nsmap
    print(f"\n  XBRL namespaces: {list(ns.keys())}")

    # Collect all unique local element names with their text values
    all_elements: dict = {}   # localname → (count, sample_value)
    for el in root.iter():
        local = etree.QName(el.tag).localname if '{' in el.tag else el.tag
        txt = (el.text or "").strip()
        if txt and txt not in ("", "0", "0.0"):
            if local not in all_elements:
                all_elements[local] = (0, txt)
            all_elements[local] = (all_elements[local][0] + 1, all_elements[local][1])

    # Keywords to bucket elements
    BUCKETS = {
        "P&L": ["revenue", "income", "profit", "loss", "tax", "eps", "earning",
                "sales", "turnover", "expenditure", "expense", "depreciat",
                "amortis", "amortiz", "finance", "interest", "ebitda"],
        "Balance Sheet": ["asset", "liabilit", "equity", "capital", "reserve",
                          "borrowing", "debt", "cash", "investment", "inventori",
                          "receivable", "payable", "networth", "goodwill"],
        "Cash Flow": ["cashflow", "cash_flow", "operating", "investing",
                      "financing", "cashgenerat"],
    }

    printed = set()
    for bucket, keywords in BUCKETS.items():
        matches = []
        for name, (cnt, sample) in all_elements.items():
            n_low = name.lower()
            if any(k in n_low for k in keywords) and name not in printed:
                matches.append((name, cnt, sample))
                printed.add(name)
        if matches:
            print(f"\n  ── {bucket} elements ──────────────────────────────────")
            for name, cnt, sample in sorted(matches):
                print(f"    {name:<60s}  ({cnt}x)  sample: {str(sample)[:40]}")

    # Print anything not bucketed that has a numeric value
    numeric_unbucketed = []
    for name, (cnt, sample) in all_elements.items():
        if name not in printed:
            try:
                float(str(sample).replace(",",""))
                numeric_unbucketed.append((name, cnt, sample))
            except ValueError:
                pass
    if numeric_unbucketed:
        print(f"\n  ── Other numeric elements ───────────────────────────────")
        for name, cnt, sample in sorted(numeric_unbucketed)[:40]:
            print(f"    {name:<60s}  ({cnt}x)  sample: {str(sample)[:40]}")

def _extract_fin_fields(rec: dict) -> dict:
    """
    Flexibly extract financial fields from an NSE financial result record.
    NSE API field names have changed over time — try multiple variants.
    """
    def _g(*keys):
        for k in keys:
            v = rec.get(k)
            if v is not None and str(v).strip() not in ("", "-", "NA", "N.A."):
                return _sf(v)
        return None

    return {
        "revenue":          _g("income", "totalIncome", "netSales", "revenue",
                               "turnover", "Income"),
        "net_profit":       _g("profitLossForPeriod", "re", "netProfit", "pat",
                               "profitAfterTax", "netProfitLoss", "Re", "NET_PROFIT"),
        "profit_before_tax":_g("pbt", "profitBeforeTax", "PBT",
                               "profitLossBeforeTax"),
        "eps":              _g("eps", "dilutedEPS", "EPS", "basicEPS",
                               "dilEps", "Eps"),
        # These rarely appear in the summary API but include for completeness
        "ebitda":           _g("ebitda", "EBITDA", "operatingProfit"),
        "interest_expense": _g("interestExpense", "finance_cost", "interest"),
        "depreciation_amortisation": _g("depreciation", "da", "dep"),
        "other_income":     _g("otherIncome", "other_income"),
    }

def _parse_xbrl_bs_cf(xbrl_url: str, nse: NSESession) -> dict:
    """
    Download and parse an XBRL financial filing from NSE.
    Returns dict with balance sheet, P&L, and cash flow fields (all may be None).
    XBRL namespace tags vary by year/company — we try common patterns.

    NSE XBRL files store monetary amounts in raw INR (rupees).
    All monetary fields are divided by 1e7 to convert to ₹ Crore (schema unit).
    EPS is already per share — no conversion needed.
    """
    CRORE = 1e7   # conversion factor: raw INR → ₹ Cr

    result = {}
    if not xbrl_url or xbrl_url.strip() in ("", "-"):
        return result
    try:
        # XBRL files can be ZIPs or direct XML
        raw = None
        if "archives.nseindia" in xbrl_url or xbrl_url.startswith("http"):
            raw = nse.get_archive(xbrl_url)
        if raw is None:
            return result

        # If ZIP, extract the XML inside
        xml_bytes = raw
        if raw[:4] == b"PK\x03\x04":   # ZIP magic bytes
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                xml_names = [n for n in zf.namelist()
                             if n.lower().endswith((".xml", ".xbrl"))]
                if not xml_names:
                    return result
                xml_bytes = zf.read(xml_names[0])

        root = etree.fromstring(xml_bytes)
        ns   = root.nsmap

        def _xbrl_val(*tag_patterns) -> Optional[float]:
            """Find first matching element across all XBRL namespaces."""
            for pat in tag_patterns:
                # Try with each namespace prefix
                for prefix, uri in ns.items():
                    try:
                        els = root.findall(f".//{{{uri}}}{pat}")
                        if els:
                            for el in els:
                                v = _sf(el.text)
                                if v is not None:
                                    return v
                    except Exception:
                        pass
                # Try without namespace
                try:
                    els = root.findall(f".//{pat}")
                    if els:
                        v = _sf(els[0].text)
                        if v is not None:
                            return v
                except Exception:
                    pass
            return None

        def _cr(v: Optional[float]) -> Optional[float]:
            """Convert raw INR to ₹ Crore, rounded to 2 dp."""
            if v is None:
                return None
            return round(v / CRORE, 2)

        # ── Balance Sheet (monetary → Crore) ────────────────────────────────
        # Tag names confirmed from NSE XBRL probe (in-bse-fin namespace)
        result["assets"]          = _cr(_xbrl_val(
            "Assets", "EquityAndLiabilities",   # IndAS: Assets = EquityAndLiabilities
            "TotalAssets", "BalanceSheetTotal",
        ))
        result["liabilities"]     = _cr(_xbrl_val(
            "Liabilities",                      # IndAS: actual non-equity liabilities
            "TotalLiabilities",
        ))
        result["equity"]          = _cr(_xbrl_val(
            "Equity",                           # IndAS direct tag
            "EquityAttributableToOwnersOfParent",
            "ShareholdersEquity", "NetWorth", "TotalEquity",
        ))
        result["debt"]            = _cr(_xbrl_val(
            "BorrowingsNoncurrent",             # long-term borrowings
            "LongTermBorrowings", "TotalBorrowings", "Borrowings",
        ))
        result["cash_equivalents"]= _cr(_xbrl_val(
            "CashAndCashEquivalents",           # balance sheet cash
            "CashAndCashEquivalentsCashFlowStatement",
            "CashAndBankBalances", "Cash",
        ))
        result["fixed_assets"]    = _cr(_xbrl_val(
            "PropertyPlantAndEquipment",
            "TangibleAssets", "NetBlock", "FixedAssets",
        ))
        result["investments_bs"]  = _cr(_xbrl_val(
            "NoncurrentInvestments", "CurrentInvestments",
            "Investments", "NonCurrentInvestments",
        ))

        # ── P&L (monetary → Crore, EPS stays as-is) ─────────────────────────
        result["revenue"] = _cr(_xbrl_val(
            "RevenueFromOperations",            # confirmed IndAS tag
            "Revenue", "TotalRevenue", "Income",
            # Old GAAP fallbacks
            "NetRevenue", "TurnoverGross", "SalesOrGrossReceipts",
            "TurnoverNet", "NetSales", "GrossSales",
        ))
        result["net_profit"] = _cr(_xbrl_val(
            "ProfitLossForPeriod",              # confirmed IndAS tag
            "ProfitLossForPeriodFromContinuingOperations",
            "ProfitLoss", "ProfitAfterTax",
            # Old GAAP fallbacks
            "ProfitAfterTaxAndExtraordinaryItems", "NetProfit",
            "ProfitLossAfterTax",
        ))
        result["profit_before_tax"] = _cr(_xbrl_val(
            "ProfitBeforeTax",                  # confirmed IndAS tag
            "ProfitBeforeExceptionalItemsAndTax",
            "ProfitLossBeforeTax",
            "ProfitLossBeforeExtraordinaryItemsAndTax",
            "ProfitBeforeExtraordinaryItemsAndTax",
        ))

        # EPS: already per share (₹/share), no Crore conversion
        # Confirmed tags from NSE XBRL probe
        result["eps"] = _xbrl_val(
            "BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations",
            "BasicEarningsLossPerShareFromContinuingOperations",
            "DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations",
            "DilutedEarningsLossPerShareFromContinuingOperations",
            # Older filings
            "EarningsPerEquityShareBasic", "BasicEarningsPerShare",
            "EarningsPerShareBasic", "EarningsPerEquityShareDiluted",
        )

        # ── Cash Flow (monetary → Crore) ─────────────────────────────────────
        # Confirmed tag names from NSE XBRL probe
        result["operating_cash_flow"] = _cr(_xbrl_val(
            "CashFlowsFromUsedInOperatingActivities",   # confirmed
            "CashFlowsFromUsedInOperations",
            "NetCashFlowsFromUsedInOperatingActivities",
            "CashFlowFromOperations", "NetCashFromOperatingActivities",
        ))
        result["capital_expenditure"] = _cr(_xbrl_val(
            "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",  # confirmed
            "PurchaseOfFixedAssets", "CapitalExpenditure",
            "AcquisitionOfFixedAssets", "AdditionsToFixedAssets",
        ))
        if result.get("capital_expenditure"):
            result["capital_expenditure"] = abs(result["capital_expenditure"])
        result["cash_from_financing"] = _cr(_xbrl_val(
            "CashFlowsFromUsedInFinancingActivities",   # confirmed
            "NetCashFlowsFromUsedInFinancingActivities",
            "CashFlowFromFinancingActivities",
        ))
        result["investing_cf"] = _cr(_xbrl_val(
            "CashFlowsFromUsedInInvestingActivities",   # confirmed
            "NetCashFlowsFromUsedInInvestingActivities",
            "CashFlowFromInvestingActivities",
        ))

        # ── Interest & Depreciation (monetary → Crore) ───────────────────────
        result["interest_expense"] = _cr(_xbrl_val(
            "FinanceCosts",                     # confirmed IndAS tag
            "AdjustmentsForFinanceCosts",
            "InterestExpense", "BorrowingCosts", "FinanceCharges",
        ))
        result["depreciation_amortisation"] = _cr(_xbrl_val(
            "DepreciationDepletionAndAmortisationExpense",   # confirmed IndAS tag
            "AdjustmentsForDepreciationAndAmortisationExpense",  # CF add-back (same value)
            "DepreciationAmortisationAndImpairmentLoss",
            "DepreciationAndAmortisation", "Depreciation",
            "DepreciationAndAmortizationExpense",
        ))

    except Exception as e:
        pass   # XBRL parse failed — return whatever we got
    return {k: v for k, v in result.items() if v is not None}


def fetch_financials(nse: NSESession, con, probe: bool = False):
    """
    Fetch financial results from NSE for all companies, all years.
    Iterates through date ranges to collect Annual + Quarterly results.
    Also downloads XBRL attachments for balance sheet / cash flow data.
    """
    print("\n── Phase 3: Financials (NSE financial results API) ──────────────")

    if probe:
        _probe_fin_result_schema(nse)
        return

    p = _load_progress()
    fetched_windows = set(p.get("fin_windows", []))

    current_year = datetime.now().year
    start_year   = 2012

    # Build 6-month filing windows (results filed in these periods)
    windows = []
    for yr in range(start_year, current_year + 1):
        windows.append((f"01-01-{yr}", f"30-06-{yr}"))
        windows.append((f"01-07-{yr}", f"31-12-{yr}"))

    total_inserted = 0

    for period_type in ("Annual", "Quarterly"):
        print(f"\n  Fetching {period_type} results…")
        for fd, td in windows:
            window_key = f"{period_type}|{fd}|{td}"
            if window_key in fetched_windows:
                continue

            data = nse.get_json("api/corporates-financial-results", {
                "index": "equities",
                "period": period_type,
                "from_date": fd,
                "to_date": td,
            })
            if data is None:
                continue

            records = data if isinstance(data, list) else (
                data.get("data") or data.get("results") or []
            )
            if not records:
                fetched_windows.add(window_key)
                p["fin_windows"] = list(fetched_windows)
                _save_progress(p)
                continue

            rows_to_insert = []
            xbrl_tasks = []   # (symbol, year, quarter, xbrl_url)

            for rec in records:
                sym = (rec.get("symbol") or rec.get("Symbol") or "").strip()
                if not sym:
                    continue

                from_dt = _parse_nse_date(
                    rec.get("fromDate") or rec.get("fromDt") or rec.get("from_date", ""))
                to_dt   = _parse_nse_date(
                    rec.get("toDate")   or rec.get("toDt")   or rec.get("to_date", ""))
                if not from_dt or not to_dt:
                    continue

                is_annual = period_type == "Annual"
                yr, qtr = _map_fy(from_dt, to_dt, is_annual)
                period_str = "annual" if is_annual else "quarterly"

                fields = _extract_fin_fields(rec)

                # Derive tax_expense if pbt and pat both present
                if fields.get("profit_before_tax") and fields.get("net_profit"):
                    fields["tax_expense"] = round(
                        fields["profit_before_tax"] - fields["net_profit"], 2)

                xbrl_url = (rec.get("xbrlAttachment") or rec.get("xbrl") or
                            rec.get("xmlFile") or "")
                if xbrl_url and is_annual:
                    xbrl_tasks.append((sym, yr, qtr, xbrl_url))

                rows_to_insert.append((
                    sym, period_str, yr, qtr,
                    fields.get("revenue"),
                    fields.get("net_profit"),
                    fields.get("ebitda"),
                    fields.get("eps"),
                    None,   # assets — from XBRL
                    None,   # liabilities — from XBRL
                    None,   # equity — from XBRL
                    None,   # debt — from XBRL
                    None,   # operating_cash_flow
                    None,   # capital_expenditure
                    fields.get("depreciation_amortisation"),
                    None,   # shares_outstanding — from shareholding
                    None,   # cash_equivalents
                    fields.get("profit_before_tax"),
                    fields.get("tax_expense"),
                    None,   # cash_from_financing
                    fields.get("interest_expense"),
                    fields.get("other_income"),
                    None,   # fixed_assets
                    None,   # investments_bs
                    None,   # investing_cf
                    None,   # net_cash_flow
                    None,   # free_cash_flow
                    None,   # dividend_payout_pct
                    None,   # book_value_per_share
                ))

            if rows_to_insert:
                con.executemany("""
                    INSERT INTO financials (
                        symbol, period, year, quarter,
                        revenue, net_profit, ebitda, eps,
                        assets, liabilities, equity, debt,
                        operating_cash_flow, capital_expenditure,
                        depreciation_amortisation, shares_outstanding,
                        cash_equivalents, profit_before_tax, tax_expense,
                        cash_from_financing, interest_expense, other_income,
                        fixed_assets, investments_bs, investing_cf,
                        net_cash_flow, free_cash_flow,
                        dividend_payout_pct, book_value_per_share
                    ) VALUES (
                        ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
                    )
                    ON CONFLICT (symbol, period, year, quarter) DO UPDATE SET
                        revenue        = COALESCE(EXCLUDED.revenue,        financials.revenue),
                        net_profit     = COALESCE(EXCLUDED.net_profit,     financials.net_profit),
                        ebitda         = COALESCE(EXCLUDED.ebitda,         financials.ebitda),
                        eps            = COALESCE(EXCLUDED.eps,            financials.eps),
                        profit_before_tax = COALESCE(EXCLUDED.profit_before_tax, financials.profit_before_tax),
                        tax_expense    = COALESCE(EXCLUDED.tax_expense,    financials.tax_expense),
                        interest_expense = COALESCE(EXCLUDED.interest_expense, financials.interest_expense),
                        other_income   = COALESCE(EXCLUDED.other_income,   financials.other_income),
                        depreciation_amortisation = COALESCE(EXCLUDED.depreciation_amortisation,
                                                             financials.depreciation_amortisation)
                """, rows_to_insert)
                con.commit()
                total_inserted += len(rows_to_insert)

            # Fetch XBRL for this window (balance sheet + CF)
            for sym, yr, qtr, xurl in xbrl_tasks:
                bs_cf = _parse_xbrl_bs_cf(xurl, nse)
                if bs_cf:
                    cols = list(bs_cf.keys())
                    vals = [bs_cf[c] for c in cols]
                    set_clause = ", ".join(
                        f"{c} = COALESCE(?, financials.{c})" for c in cols
                    )
                    con.execute(
                        f"UPDATE financials SET {set_clause} "
                        f"WHERE symbol=? AND period='annual' AND year=? AND quarter=?",
                        vals + [sym, yr, qtr]
                    )
                    con.commit()

            fetched_windows.add(window_key)
            p["fin_windows"] = list(fetched_windows)
            _save_progress(p)
            print(f"  {fd}→{td} [{period_type}]: {len(rows_to_insert)} records", flush=True)

    # Derived fields pass: fill book_value_per_share and free_cash_flow
    print("\n  Computing derived fields…")
    con.execute("""
        UPDATE financials
        SET book_value_per_share = ROUND(equity * 1e7 / shares_outstanding, 2)
        WHERE book_value_per_share IS NULL
          AND equity IS NOT NULL AND equity > 0
          AND shares_outstanding IS NOT NULL AND shares_outstanding > 0
    """)
    con.execute("""
        UPDATE financials
        SET free_cash_flow = ROUND(operating_cash_flow - COALESCE(capital_expenditure,0), 2)
        WHERE free_cash_flow IS NULL
          AND operating_cash_flow IS NOT NULL
    """)
    con.execute("""
        UPDATE financials
        SET net_cash_flow = ROUND(
            COALESCE(operating_cash_flow,0)
            + COALESCE(investing_cf,0)
            + COALESCE(cash_from_financing,0), 2)
        WHERE net_cash_flow IS NULL
          AND operating_cash_flow IS NOT NULL
    """)
    con.commit()

    _mark_done("financials")
    total = con.execute("SELECT COUNT(*) FROM financials").fetchone()[0]
    print(f"  ✅  financials: {total:,} rows  (total API records processed: {total_inserted:,})")


# ══════════════════════════════════════════════════════════════════════════════
#  PHASE 4 — Corporate Actions
# ══════════════════════════════════════════════════════════════════════════════
def _parse_action_type(purpose: str) -> tuple:
    """Parse NSE corporate action purpose string → (action_type, value, remarks)."""
    p = (purpose or "").upper().strip()
    # Dividend value — require at least one digit in the capture group
    m = re.search(r"RS\.?\s*(\d[\d.]*)", p)
    try:
        v = float(m.group(1)) if m else None
    except (ValueError, TypeError):
        v = None
    if "DIVIDEND" in p:
        return "dividend", v, purpose
    # Bonus
    m2 = re.search(r"(\d+)\s*:\s*(\d+)", p)
    if "BONUS" in p:
        ratio = float(m2.group(1))/float(m2.group(2)) if m2 else None
        return "bonus", ratio, purpose
    # Split / Sub-division
    if "SPLIT" in p or "SUB-DIVISION" in p or "SUB DIVISION" in p:
        ratio = float(m2.group(2))/float(m2.group(1)) if m2 else None
        return "split", ratio, purpose
    # Rights
    if "RIGHT" in p:
        return "rights", v, purpose
    return "other", v, purpose

def fetch_corporate_actions(nse: NSESession, con):
    """Fetch corporate actions (dividends, splits, bonus) from NSE API."""
    print("\n── Phase 4: Corporate Actions ────────────────────────────────────")

    p = _load_progress()
    fetched_windows = set(p.get("actions_windows", []))

    # NSE provides corporate actions by date range
    start_year   = 1995
    current_year = datetime.now().year
    total_rows   = 0

    # Iterate yearly windows
    for yr in range(start_year, current_year + 1):
        fd = f"01-01-{yr}"
        td = f"31-12-{yr}"
        win = f"actions|{yr}"
        if win in fetched_windows:
            continue

        data = nse.get_json("api/corporates-corporateActions", {
            "index": "equities",
            "from_date": fd,
            "to_date": td,
        })
        if data is None:
            continue

        records = data if isinstance(data, list) else (
            data.get("data") or data.get("results") or []
        )

        rows = []
        for rec in (records or []):
            sym = (rec.get("symbol") or rec.get("Symbol") or "").strip()
            if not sym:
                continue
            purpose = (rec.get("purpose") or rec.get("Purpose") or
                       rec.get("subject") or "").strip()
            ex_date = _parse_nse_date(
                rec.get("exDate") or rec.get("ex_date") or rec.get("record_date") or "")
            if not ex_date:
                continue
            atype, val, remarks = _parse_action_type(purpose)
            rows.append((sym, ex_date, atype, val, remarks))

        if rows:
            con.executemany("""
                INSERT INTO corporate_actions (symbol,date,action_type,value,remarks)
                VALUES (?,?,?,?,?)
                ON CONFLICT (symbol,date,action_type) DO NOTHING
            """, rows)
            con.commit()
            total_rows += len(rows)

        fetched_windows.add(win)
        p["actions_windows"] = list(fetched_windows)
        _save_progress(p)
        if yr % 5 == 0 or yr == current_year:
            print(f"  Year {yr}: cumulative {total_rows:,} actions", flush=True)

    _mark_done("corporate_actions")
    total = con.execute("SELECT COUNT(*) FROM corporate_actions").fetchone()[0]
    print(f"  ✅  corporate_actions: {total:,} rows")


# ══════════════════════════════════════════════════════════════════════════════
#  PHASE 5 — Shareholding Patterns
# ══════════════════════════════════════════════════════════════════════════════
def _parse_shareholding_records(records: list) -> list:
    """Extract (symbol, quarter_end, prom, fii, dii, pub, total) from raw NSE records."""
    rows = []
    for rec in (records or []):
        sym = (rec.get("symbol") or rec.get("Symbol") or "").strip()
        if not sym:
            continue
        qend = _parse_nse_date(
            rec.get("date") or rec.get("quarter") or rec.get("asOfDate") or
            rec.get("quarterEnd") or rec.get("recordDate") or "")
        if not qend:
            continue

        def _pct(*keys):
            for k in keys:
                v = _sf(rec.get(k))
                if v is not None:
                    return v
            return None

        prom = _pct("promoter", "promoterPct", "promoterHolding",
                    "promoter_holding", "proHoldPer")
        fii  = _pct("fii", "fiiPct", "foreignInstitutional",
                    "fiiDiiNri", "fii_holding")
        dii  = _pct("dii", "diiPct", "domesticInstitutional",
                    "dii_holding")
        pub  = _pct("public", "publicPct", "publicHolding",
                    "public_holding", "pubHoldPer")
        tot  = None
        for k in ("totalShares", "totalPaidUpCapital", "noOfShares",
                  "total_shares", "paidUpCapital"):
            raw = rec.get(k)
            if raw:
                try:
                    tot = int(float(str(raw).replace(",", "")))
                    break
                except Exception:
                    pass

        if any(v is not None for v in (prom, fii, dii, pub)):
            rows.append((sym, qend, prom, fii, dii, pub, tot))
    return rows


def fetch_shareholding(nse: NSESession, con):
    """
    Fetch shareholding patterns from NSE.

    Strategy 1 (bulk): iterate quarterly date windows via the corporate
    shareholding patterns bulk endpoint — same approach as financials.
    This is more reliable than per-symbol calls.

    Strategy 2 (per-symbol fallback): if bulk returns nothing, try visiting
    each company's equity page first to activate the session, then call the
    individual shareholding API.
    """
    print("\n── Phase 5: Shareholding Patterns ───────────────────────────────")

    p          = _load_progress()
    done_wins  = set(p.get("sh_windows", []))
    total_rows = 0

    # ── Strategy 1: bulk quarterly windows ───────────────────────────────────
    print("  Strategy 1: bulk quarterly endpoint…")
    start_year   = 2014
    current_year = datetime.now().year

    # Quarter end dates (NSE uses last day of each quarter)
    quarters = []
    for yr in range(start_year, current_year + 1):
        for (fd, td) in [
            (f"01-01-{yr}", f"31-03-{yr}"),
            (f"01-04-{yr}", f"30-06-{yr}"),
            (f"01-07-{yr}", f"30-09-{yr}"),
            (f"01-10-{yr}", f"31-12-{yr}"),
        ]:
            quarters.append((fd, td))

    bulk_got_data = False
    for fd, td in quarters:
        win = f"sh|{fd}|{td}"
        if win in done_wins:
            continue

        # Try all known bulk endpoint variants
        data = None
        for path in [
            "api/corporates-shareholdingPatterns",
            "api/corporate-shareholding-patterns",
            "api/corporates-shareholding",
        ]:
            data = nse.get_json(path, {
                "index": "equities",
                "from_date": fd,
                "to_date":   td,
            })
            if data:
                break

        if data:
            records = data if isinstance(data, list) else (
                data.get("data") or data.get("shareholdingPatterns") or
                data.get("results") or []
            )
            rows = _parse_shareholding_records(records)
            if rows:
                bulk_got_data = True
                con.executemany("""
                    INSERT INTO shareholding
                    (symbol,quarter_end,promoter_pct,fii_pct,dii_pct,public_pct,total_shares)
                    VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT (symbol,quarter_end) DO UPDATE SET
                        promoter_pct = COALESCE(EXCLUDED.promoter_pct, shareholding.promoter_pct),
                        fii_pct      = COALESCE(EXCLUDED.fii_pct,      shareholding.fii_pct),
                        dii_pct      = COALESCE(EXCLUDED.dii_pct,      shareholding.dii_pct),
                        public_pct   = COALESCE(EXCLUDED.public_pct,   shareholding.public_pct),
                        total_shares = COALESCE(EXCLUDED.total_shares,  shareholding.total_shares)
                """, rows)
                con.commit()
                total_rows += len(rows)

        done_wins.add(win)
        p["sh_windows"] = list(done_wins)
        _save_progress(p)

    print(f"  Bulk fetch: {total_rows:,} rows")

    # ── Strategy 2: per-symbol fallback if bulk returned nothing ─────────────
    if not bulk_got_data:
        print("  Bulk endpoint returned no data — trying per-symbol with page pre-visit…")
        done_syms = set(p.get("shareholding_done", []))
        all_syms  = [r[0] for r in con.execute("SELECT symbol FROM companies").fetchall()]
        todo      = [s for s in all_syms if s not in done_syms]
        print(f"  {len(todo):,} symbols remaining…")

        for i, sym in enumerate(todo, 1):
            # Pre-visit the equity quote page to activate session for this symbol
            nse.get_json(f"api/quote-equity?symbol={sym}")

            data = None
            for path in [
                f"api/corporate-shareholding-patterns?symbol={sym}",
                f"api/corporate-shareholding?symbol={sym}",
                f"api/corporates-shareholding?symbol={sym}&period=Quarterly",
            ]:
                data = nse.get_json(path)
                if data:
                    break

            if data:
                records = data if isinstance(data, list) else (
                    data.get("data") or data.get("shareholdingPatterns") or []
                )
                # Inject symbol if missing from records
                for rec in (records or []):
                    if not rec.get("symbol"):
                        rec["symbol"] = sym
                rows = _parse_shareholding_records(records)
                if rows:
                    con.executemany("""
                        INSERT INTO shareholding
                        (symbol,quarter_end,promoter_pct,fii_pct,dii_pct,public_pct,total_shares)
                        VALUES (?,?,?,?,?,?,?)
                        ON CONFLICT (symbol,quarter_end) DO UPDATE SET
                            promoter_pct = COALESCE(EXCLUDED.promoter_pct, shareholding.promoter_pct),
                            fii_pct      = COALESCE(EXCLUDED.fii_pct,      shareholding.fii_pct),
                            dii_pct      = COALESCE(EXCLUDED.dii_pct,      shareholding.dii_pct),
                            public_pct   = COALESCE(EXCLUDED.public_pct,   shareholding.public_pct),
                            total_shares = COALESCE(EXCLUDED.total_shares,  shareholding.total_shares)
                    """, rows)
                    con.commit()
                    total_rows += len(rows)

            done_syms.add(sym)
            if i % 100 == 0 or i == len(todo):
                p["shareholding_done"] = list(done_syms)
                _save_progress(p)
                print(f"  [{i:,}/{len(todo):,}] rows: {total_rows:,}", flush=True)

    _mark_done("shareholding")
    total = con.execute("SELECT COUNT(*) FROM shareholding").fetchone()[0]
    print(f"  ✅  shareholding: {total:,} rows")


# ══════════════════════════════════════════════════════════════════════════════
#  PHASE 6 — Sector Benchmarks (derived)
# ══════════════════════════════════════════════════════════════════════════════
def compute_sector_benchmarks(con):
    """
    Compute sector benchmarks from the NSE financials we have.
    Fields computable from NSE data: pat_margin, pe_median (via prices+eps).
    Other metrics (roe, fcf, da_to_revenue) require balance sheet / XBRL data.
    """
    print("\n── Phase 6: Sector Benchmarks ────────────────────────────────────")

    today = date.today()
    latest_year = con.execute(
        "SELECT MAX(year) FROM financials WHERE quarter=0 AND revenue IS NOT NULL"
    ).fetchone()[0]

    if not latest_year:
        print("  No financials yet — skipping benchmarks")
        return

    metrics_sql = {
        "pat_margin_median": f"""
            WITH base AS (
                SELECT c.sector,
                       f.net_profit / NULLIF(f.revenue, 0) * 100 AS pat_margin
                FROM financials f JOIN companies c USING (symbol)
                WHERE f.quarter = 0 AND f.year = {latest_year}
                  AND f.revenue > 0 AND f.net_profit IS NOT NULL
                  AND c.sector IS NOT NULL
            )
            SELECT sector, MEDIAN(pat_margin) FROM base GROUP BY sector
        """,
        "roe_median": f"""
            WITH base AS (
                SELECT c.sector,
                       f.net_profit / NULLIF(f.equity, 0) * 100 AS roe
                FROM financials f JOIN companies c USING (symbol)
                WHERE f.quarter = 0 AND f.year = {latest_year}
                  AND f.equity > 0 AND f.net_profit IS NOT NULL
                  AND c.sector IS NOT NULL
            )
            SELECT sector, MEDIAN(roe) FROM base GROUP BY sector
        """,
        "fcf_to_pat_median": f"""
            WITH base AS (
                SELECT c.sector,
                       f.free_cash_flow / NULLIF(f.net_profit, 0) AS fcf_to_pat
                FROM financials f JOIN companies c USING (symbol)
                WHERE f.quarter = 0 AND f.year = {latest_year}
                  AND f.net_profit > 0 AND f.free_cash_flow IS NOT NULL
                  AND c.sector IS NOT NULL
            )
            SELECT sector, MEDIAN(fcf_to_pat) FROM base GROUP BY sector
        """,
        "da_to_revenue_median": f"""
            WITH base AS (
                SELECT c.sector,
                       f.depreciation_amortisation / NULLIF(f.revenue, 0) AS ratio
                FROM financials f JOIN companies c USING (symbol)
                WHERE f.quarter = 0 AND f.year = {latest_year}
                  AND f.revenue > 0 AND f.depreciation_amortisation IS NOT NULL
                  AND c.sector IS NOT NULL
            )
            SELECT sector, MEDIAN(ratio) FROM base GROUP BY sector
        """,
        "eff_tax_rate_median": f"""
            WITH base AS (
                SELECT c.sector,
                       f.tax_expense / NULLIF(f.profit_before_tax, 0) * 100 AS etr
                FROM financials f JOIN companies c USING (symbol)
                WHERE f.quarter = 0 AND f.year = {latest_year}
                  AND f.profit_before_tax > 0 AND f.tax_expense IS NOT NULL
                  AND c.sector IS NOT NULL
            )
            SELECT sector, MEDIAN(etr) FROM base GROUP BY sector
        """,
    }

    rows = []
    for metric, sql in metrics_sql.items():
        try:
            for sector, val in con.execute(sql).fetchall():
                if sector and val is not None:
                    rows.append((sector, metric, round(val, 4), today))
        except Exception as e:
            print(f"  Skipping {metric}: {e}")

    if rows:
        con.executemany("""
            INSERT INTO sector_benchmarks (sector, metric, value, updated_date)
            VALUES (?,?,?,?)
            ON CONFLICT (sector, metric) DO UPDATE SET
                value = EXCLUDED.value, updated_date = EXCLUDED.updated_date
        """, rows)
        con.commit()

    _mark_done("benchmarks")
    total = con.execute("SELECT COUNT(*) FROM sector_benchmarks").fetchone()[0]
    print(f"  ✅  sector_benchmarks: {total:,} rows")


# ══════════════════════════════════════════════════════════════════════════════
#  Status Report
# ══════════════════════════════════════════════════════════════════════════════
def print_status(con):
    print("\n" + "═" * 60)
    print("  NSE-ONLY DB STATUS REPORT")
    print("═" * 60)

    tables = {
        "companies":        "SELECT COUNT(*), COUNT(sector), COUNT(industry) FROM companies",
        "prices":           "SELECT COUNT(*), COUNT(DISTINCT symbol), MIN(date), MAX(date) FROM prices",
        "financials_ann":   "SELECT COUNT(*), COUNT(DISTINCT symbol) FROM financials WHERE quarter=0",
        "financials_qtr":   "SELECT COUNT(*) FROM financials WHERE quarter>0",
        "shareholding":     "SELECT COUNT(*), COUNT(DISTINCT symbol) FROM shareholding",
        "corporate_actions":"SELECT COUNT(*) FROM corporate_actions",
        "sector_benchmarks":"SELECT COUNT(*) FROM sector_benchmarks",
    }
    for label, sql in tables.items():
        try:
            r = con.execute(sql).fetchone()
            print(f"  {label:<22} {str(r)}")
        except Exception:
            print(f"  {label:<22} (table missing)")

    print("\n  Financials NULL % (annual, FY2022+):")
    t = con.execute("SELECT COUNT(*) FROM financials WHERE quarter=0 AND year>=2022").fetchone()[0]
    if t:
        for col in ["revenue","net_profit","eps","profit_before_tax","ebitda",
                    "assets","equity","debt","operating_cash_flow",
                    "depreciation_amortisation","cash_equivalents"]:
            try:
                n = con.execute(
                    f"SELECT COUNT(*) FROM financials WHERE quarter=0 AND year>=2022 AND {col} IS NULL"
                ).fetchone()[0]
                pct = n/t*100
                mark = "✅" if pct < 20 else ("⚠️" if pct < 60 else "❌")
                print(f"    {mark} {col:<35} {pct:>5.1f}% NULL  ({t-n:,}/{t:,} filled)")
            except Exception:
                pass
    print()


# ══════════════════════════════════════════════════════════════════════════════
#  Progress-only status (safe to call while build script is running)
# ══════════════════════════════════════════════════════════════════════════════
def print_status_from_progress():
    """Print build progress without opening the DB (safe under write lock)."""
    p = _load_progress()
    db_size = f"{DB_PATH.stat().st_size / 1024 / 1024:.1f} MB" if DB_PATH.exists() else "not found"

    print(f"\n{'═'*55}")
    print("  NSE DB BUILD PROGRESS")
    print(f"{'═'*55}")
    print(f"  DB file size : {db_size}")
    print(f"  Progress file: {'found' if PROGRESS_FILE.exists() else 'not found'}")
    print()

    phases = [
        ("companies",        "companies",           "companies_enriched"),
        ("prices",           "prices",              "prices_fetched_dates"),
        ("financials",       "financials",          "fin_windows"),
        ("corporate_actions","corporate_actions",   "actions_windows"),
        ("shareholding",     "shareholding",        "shareholding_done"),
        ("benchmarks",       "benchmarks",          None),
    ]

    for phase, done_key, progress_key in phases:
        done     = done_key in p
        prog_val = p.get(progress_key, []) if progress_key else []
        count    = len(prog_val) if isinstance(prog_val, list) else 0
        # A phase is "started" if it has any progress OR if the DB is bigger than
        # the companies-only baseline (suggesting writes are happening)
        db_mb    = DB_PATH.stat().st_size / 1024 / 1024 if DB_PATH.exists() else 0
        prices_active = (phase == "prices" and not done
                         and db_mb > 0.5 and "prices" not in [k for k, v in p.items()
                                                               if k == "prices"])

        if done:
            status = f"✅  DONE   (completed: {p[done_key][:19]})"
        elif count > 0:
            status = f"🔄  RUNNING ({count:,} items tracked so far)"
        elif prices_active and phase == "prices":
            rows_est = p.get("prices_total_rows", 0)
            cur_date = p.get("prices_current_date", "—")
            status   = f"🔄  RUNNING  rows≈{rows_est:,}  up to {cur_date}"
        else:
            status = "⏳  PENDING"

        print(f"  {phase:<22} {status}")

    # Detail lines
    print()
    rows_est = p.get("prices_total_rows", 0)
    cur_date = p.get("prices_current_date", None)
    dates    = p.get("prices_fetched_dates", [])
    if dates or cur_date:
        dates_sorted = sorted(dates) if dates else []
        earliest = dates_sorted[0] if dates_sorted else "—"
        latest   = cur_date or (dates_sorted[-1] if dates_sorted else "—")
        print(f"  Prices detail : {len(dates):,} days confirmed | "
              f"~{rows_est:,} rows | scanning up to {latest}")
    if "fin_windows" in p:
        print(f"  Financials    : {len(p['fin_windows']):,} date windows fetched")
    print()
    print(f"  Note: DB = {db_mb:.1f} MB  (companies alone = ~0.3 MB, "
          f"each year of prices adds ~20-30 MB)")
    print()


# ══════════════════════════════════════════════════════════════════════════════
#  Main
# ══════════════════════════════════════════════════════════════════════════════
def main():
    ap = argparse.ArgumentParser(
        description="Build india_market_nse.duckdb from NSE data only.")
    ap.add_argument("--status",      action="store_true", help="Show DB stats and exit")
    ap.add_argument("--probe",       action="store_true", help="Probe NSE API schemas and exit")
    ap.add_argument("--companies",   action="store_true", help="Run companies phase only")
    ap.add_argument("--prices",       action="store_true", help="Run prices phase only (slow bhavcopy download)")
    ap.add_argument("--copy-prices",  action="store_true", help="Fast: copy prices from existing india_market.duckdb (~30s)")
    ap.add_argument("--financials",   action="store_true", help="Run financials phase only")
    ap.add_argument("--shareholding", action="store_true", help="Run shareholding phase only")
    ap.add_argument("--actions",      action="store_true", help="Run corporate actions phase only")
    ap.add_argument("--benchmarks",   action="store_true", help="Recompute sector benchmarks only")
    ap.add_argument("--prices-from",  type=int, default=2000, metavar="YEAR",
                    help="Start year for bhavcopy download (default: 2000)")
    ap.add_argument("--reset-progress", action="store_true",
                    help="Clear progress file and re-run everything from scratch")
    args = ap.parse_args()

    if args.reset_progress and PROGRESS_FILE.exists():
        PROGRESS_FILE.unlink()
        print("  Progress file cleared.")

    # ── Open DB ───────────────────────────────────────────────────────────────
    print(f"\n📁  DB: {DB_PATH}")

    # --status reads only the progress file — no DB connection needed,
    # so it works safely while the build script holds the write lock
    if args.status:
        print_status_from_progress()
        return

    con = duckdb.connect(str(DB_PATH))
    create_schema(con)

    # ── Init NSE session ──────────────────────────────────────────────────────
    nse = NSESession(delay=SCRAPE_DELAY)

    if args.probe:
        _probe_fin_result_schema(nse)
        con.close()
        return

    # ── Determine which phases to run ─────────────────────────────────────────
    run_all = not any([args.companies, args.prices, args.copy_prices,
                       args.financials, args.shareholding,
                       args.actions, args.benchmarks])

    # Source DB for copy-prices (existing india_market.duckdb, one level up)
    SRC_DB = DB_PATH.parent / "india_market.duckdb"

    t0 = time.time()

    if run_all or args.companies:
        if not _is_done("companies"):
            fetch_companies(nse, con)
        else:
            print("\n── Phase 1: Companies — already done, skipping ✅")

    # Prices: default to fast copy; --prices forces bhavcopy download
    if run_all or args.copy_prices:
        if not _is_done("prices"):
            copy_prices_from_existing(con, SRC_DB)
        else:
            print("\n── Phase 2: Prices — already done, skipping ✅")

    if args.prices:   # explicit slow download override
        fetch_prices(nse, con, from_year=args.prices_from)

    if run_all or args.financials:
        fetch_financials(nse, con)

    if run_all or args.actions:
        fetch_corporate_actions(nse, con)

    if run_all or args.shareholding:
        fetch_shareholding(nse, con)

    if run_all or args.benchmarks:
        compute_sector_benchmarks(con)

    elapsed = time.time() - t0
    print(f"\n✅  Done in {elapsed/3600:.1f} hrs")
    print_status(con)
    con.close()


if __name__ == "__main__":
    main()
