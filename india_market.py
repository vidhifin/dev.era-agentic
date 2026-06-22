#!/usr/bin/env python3
"""
India Market Database — Full 5-Table Builder & Daily Updater
=============================================================
Tables:
  1. companies        — NSE listed equities (symbol, name, sector, industry)
  2. prices           — Daily OHLCV from NSE Bhavcopy archives (~25M rows, 30yr)
  3. financials       — Annual P&L + Balance Sheet from Screener.in
  4. corporate_actions— Dividends, splits, buybacks from NSE archives
  5. shareholding     — Quarterly promoter/FII/DII/public % from Screener.in

Usage:
  python3 india_market.py              # initial build (all tables)
  python3 india_market.py --prices     # (re)build price history only
  python3 india_market.py --financials # refresh financials only
  python3 india_market.py --update     # daily update (today's prices only)
  python3 india_market.py --status     # print DB stats
  python3 india_market.py --test TCS RELIANCE  # verify data for tickers

Run time estimates:
  Price history (30yr): ~25-40 min (3 workers, polite pacing, ~7800 days)
  Financials (2000 co): ~2-4 hrs (1.2s delay per company)
  Shareholding:         ~2-4 hrs (same as financials)
"""

import io, os, random, re, sys, time, zipfile, warnings, argparse, traceback, queue, threading
warnings.filterwarnings("ignore")

# ── Dependency bootstrap ──────────────────────────────────────────────────────
def _pip(*args):
    import subprocess
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "--quiet", "--break-system-packages", *args],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

_DEPS = [
    ("duckdb",        "duckdb"),
    ("pandas",        "pandas"),
    ("requests",      "requests"),
    ("beautifulsoup4","bs4"),
    ("lxml",          "lxml"),
    ("tqdm",          "tqdm"),
]
print("⏳  Checking dependencies…", flush=True)
for _pkg, _imp in _DEPS:
    try:
        __import__(_imp)
    except ImportError:
        print(f"   Installing {_pkg}…", flush=True)
        _pip(_pkg)
print("   ✅  Dependencies ready.\n", flush=True)

# ── Runtime imports ───────────────────────────────────────────────────────────
import duckdb
import pandas as pd
import requests as req
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm

# ══════════════════════════════════════════════════════════════════════════════
#  CONFIG
# ══════════════════════════════════════════════════════════════════════════════
import db_config  # reads .env and resolves local-vs-MotherDuck target
DB_PATH      = db_config.db_target()   # human-readable label for banners/logs
PRICE_YEARS  = 30   # years of price history to download
WORKERS      = 3    # parallel bhavcopy download workers (keep low to avoid NSE rate-limit)
SCRAPE_DELAY = 1.2  # seconds between Screener.in requests (be polite)
DOWNLOAD_DELAY = 0.3  # seconds between bhavcopy requests per worker

_BHAV_HDR = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
}
_SCR_HDR = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

# Keep-alive session reused across Screener requests.
_SCR_SESSION = req.Session()


def _screener_get(url, headers=None, tries=5, base_delay=2.0, timeout=25):
    """GET a Screener URL with **exponential backoff + jitter**.

    Retries on 429 (rate-limit) and 5xx, and on connection errors (incl. the
    IP-block 'connection refused / network unreachable' that a request burst
    triggers). Honors a numeric Retry-After header. Backoff doubles per attempt
    (2s → 4 → 8 → 16 → 32, capped 90s). Returns the 200 Response, else None.

    Without this, a single 429/blip made the scraper skip a URL and fall back to
    the stale consolidated page (see COLPAL freeze) — or drop the company entirely.
    """
    headers = headers or _SCR_HDR
    delay = base_delay
    for attempt in range(tries):
        try:
            r = _SCR_SESSION.get(url, headers=headers, timeout=timeout)
            if r.status_code == 200:
                return r
            if r.status_code in (429, 500, 502, 503, 504):
                ra = r.headers.get("Retry-After", "")
                wait = float(ra) if ra.isdigit() else delay
                time.sleep(min(wait, 90) + random.random())
                delay = min(delay * 2, 90)
                continue
            return None                      # other 4xx → don't retry
        except Exception:                    # conn refused / unreachable / timeout
            if attempt == tries - 1:
                return None
            time.sleep(min(delay, 90) + random.random())
            delay = min(delay * 2, 90)
    return None


# ══════════════════════════════════════════════════════════════════════════════
#  DATABASE
# ══════════════════════════════════════════════════════════════════════════════
def get_db() -> duckdb.DuckDBPyConnection:
    """Return a fresh DuckDB connection (thread-local — do NOT share across threads)."""
    return db_config.connect()


def init_db():
    """Create all 5 tables + indexes if they don't exist."""
    con = get_db()
    con.execute("""
        CREATE TABLE IF NOT EXISTS companies (
            symbol       TEXT PRIMARY KEY,
            company_name TEXT,
            sector       TEXT,
            industry     TEXT,
            isin         TEXT,
            listing_date TEXT
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS prices (
            symbol  TEXT    NOT NULL,
            date    DATE    NOT NULL,
            open    DOUBLE,
            high    DOUBLE,
            low     DOUBLE,
            close   DOUBLE,
            volume  BIGINT,
            PRIMARY KEY (symbol, date)
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS financials (
            symbol      TEXT,
            period      TEXT,   -- 'annual' or 'quarterly'
            year        INTEGER,
            quarter     INTEGER,  -- 0 for annual, 1-4 for quarterly
            revenue     DOUBLE,   -- crores INR
            net_profit  DOUBLE,
            ebitda      DOUBLE,
            eps         DOUBLE,
            assets      DOUBLE,
            liabilities DOUBLE,
            equity      DOUBLE,
            debt        DOUBLE,
            PRIMARY KEY (symbol, period, year, quarter)
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS corporate_actions (
            symbol      TEXT,
            date        DATE,
            action_type TEXT,   -- 'dividend', 'split', 'bonus', 'rights', 'buyback'
            value       DOUBLE, -- dividend amount / split ratio
            remarks     TEXT,
            PRIMARY KEY (symbol, date, action_type)
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS shareholding (
            symbol        TEXT,
            quarter_end   DATE,
            promoter_pct  DOUBLE,
            fii_pct       DOUBLE,
            dii_pct       DOUBLE,
            public_pct    DOUBLE,
            total_shares  BIGINT,
            PRIMARY KEY (symbol, quarter_end)
        )
    """)
    # Track which bhavcopy dates have been fetched (avoid re-download on restart)
    con.execute("""
        CREATE TABLE IF NOT EXISTS fetched_dates (
            date DATE PRIMARY KEY
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS sector_benchmarks (
            sector       TEXT,
            metric       TEXT,   -- 'pe_median', 'ev_ebitda_median', 'fcf_yield_median', etc.
            value        DOUBLE,
            updated_date DATE,
            PRIMARY KEY (sector, metric)
        )
    """)
    # ── Guidance table — structured forward guidance extracted from concalls/reports ──
    con.execute("""
        CREATE TABLE IF NOT EXISTS guidance (
            symbol           TEXT     NOT NULL,
            fiscal_year      INTEGER  NOT NULL,  -- e.g. 2026 for FY2026
            metric           TEXT     NOT NULL,  -- 'revenue_growth', 'loan_book_growth',
                                                 -- 'ebitda_margin', 'capex', 'net_interest_margin',
                                                 -- 'volume_growth', 'deposit_growth', etc.
            value            DOUBLE,             -- numeric value; growth rates as decimals (0.15 = 15%)
            unit             TEXT,               -- 'pct', 'cr', 'abs'
            confidence       TEXT,               -- 'explicit' | 'implied'
            source_doc_type  TEXT,               -- 'concall', 'annual_report', 'investor_ppt', 'news'
            source_quarter   TEXT,               -- e.g. 'Q3FY25'
            verbatim_quote   TEXT,               -- exact sentence from source
            extracted_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (symbol, fiscal_year, metric, source_quarter)
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS idx_guidance_sym ON guidance(symbol)")
    # Indexes for fast queries
    con.execute("CREATE INDEX IF NOT EXISTS idx_prices_sym ON prices(symbol)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_fin_sym    ON financials(symbol)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_ca_sym     ON corporate_actions(symbol)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_sh_sym     ON shareholding(symbol)")
    con.close()
    print("   ✅  Database schema ready.\n", flush=True)


def migrate_financials_schema():
    """
    Add valuation columns to the financials table if they don't already exist.
    Safe to call multiple times — skips columns that are already present.
    New columns:
      operating_cash_flow      — cash generated from operations (₹ Cr)
      capital_expenditure      — capex / purchase of fixed assets (₹ Cr, positive = outflow)
      depreciation_amortisation— D&A charged in P&L (₹ Cr)
      shares_outstanding       — total shares in issue (absolute count)
      cash_equivalents         — cash & bank balances from balance sheet (₹ Cr)
      profit_before_tax        — PBT from P&L (₹ Cr)
      tax_expense              — income tax expense (₹ Cr); = PBT - PAT
    """
    con = get_db()
    existing = {r[0] for r in con.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'financials'"
    ).fetchall()}
    new_cols = [
        ("operating_cash_flow",       "DOUBLE"),
        ("capital_expenditure",       "DOUBLE"),
        ("depreciation_amortisation", "DOUBLE"),
        ("shares_outstanding",        "DOUBLE"),
        ("cash_equivalents",          "DOUBLE"),
        ("profit_before_tax",         "DOUBLE"),
        ("tax_expense",               "DOUBLE"),
        ("book_value_per_share",      "DOUBLE"),
        ("operating_profit",          "DOUBLE"),
        ("ebit",                      "DOUBLE"),
        ("equity_capital",            "DOUBLE"),
        ("reserves",                  "DOUBLE"),
        ("cwip",                      "DOUBLE"),
    ]
    added = []
    for col, dtype in new_cols:
        if col not in existing:
            con.execute(f"ALTER TABLE financials ADD COLUMN {col} {dtype}")
            added.append(col)
    con.close()
    if added:
        print(f"   ✅  Migration: added {len(added)} columns to financials: {', '.join(added)}", flush=True)
    else:
        print("   ✅  Migration: financials schema already up to date.", flush=True)


def db_stats() -> dict:
    con = get_db()
    stats = {}
    for tbl in ("companies", "prices", "financials", "corporate_actions", "shareholding"):
        stats[tbl] = con.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
    stats["oldest_price"] = con.execute("SELECT MIN(date) FROM prices").fetchone()[0]
    stats["newest_price"] = con.execute("SELECT MAX(date) FROM prices").fetchone()[0]
    stats["fetched_dates"] = con.execute("SELECT COUNT(*) FROM fetched_dates").fetchone()[0]
    con.close()
    return stats


def print_stats():
    # Skip the global whole-DB stats dump for queue/worker runs (--result-json set):
    # it's irrelevant to a single run and clutters the Data-Ops detail. The per-run
    # Results + Companies table carry the per-run truth. Force with ERA_PRINT_DB_STATS=1.
    if _RESULT_JSON_PATH and os.getenv("ERA_PRINT_DB_STATS", "0").strip() not in ("1", "true", "yes", "on"):
        return
    s = db_stats()
    print("\n📊  Database Statistics")
    print("─" * 45)
    print(f"   Companies:         {s['companies']:>10,}")
    print(f"   Price rows:        {s['prices']:>10,}")
    print(f"   Financial records: {s['financials']:>10,}")
    print(f"   Corporate actions: {s['corporate_actions']:>10,}")
    print(f"   Shareholding rows: {s['shareholding']:>10,}")
    print(f"   Price date range:  {s['oldest_price']} → {s['newest_price']}")
    print(f"   Trading days fetched: {s['fetched_dates']:,}")
    print("─" * 45 + "\n")


# ══════════════════════════════════════════════════════════════════════════════
#  TABLE 1 — COMPANIES  (NSE equity listing)
# ══════════════════════════════════════════════════════════════════════════════
def load_companies() -> list:
    """
    Download full NSE equity list from public NSE archive.
    Returns list of symbol strings.
    """
    print("📋  Loading NSE company list…", flush=True)
    url = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
    try:
        r = req.get(url, headers=_BHAV_HDR, timeout=30)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        df.columns = [c.strip() for c in df.columns]

        # Normalise column names
        col_map = {}
        for c in df.columns:
            cu = c.upper().strip()
            if "SYMBOL" in cu:                col_map[c] = "symbol"
            elif "NAME" in cu:                col_map[c] = "company_name"
            elif "ISIN" in cu:                col_map[c] = "isin"
            elif "DATE" in cu and "LIST" in cu: col_map[c] = "listing_date"
        df = df.rename(columns=col_map)

        for req_col in ("symbol", "company_name"):
            if req_col not in df.columns:
                raise ValueError(f"Column '{req_col}' not found in NSE equity list")

        df["symbol"]       = df["symbol"].str.strip().str.upper()
        df["company_name"] = df["company_name"].str.strip()
        df["sector"]       = None
        df["industry"]     = None
        if "isin"         not in df.columns: df["isin"]         = None
        if "listing_date" not in df.columns: df["listing_date"] = None

        rows = df[["symbol","company_name","sector","industry","isin","listing_date"]].to_dict("records")

        con = get_db()
        con.executemany("""
            INSERT INTO companies
            (symbol, company_name, sector, industry, isin, listing_date)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (symbol) DO UPDATE SET
                company_name = excluded.company_name,
                isin         = COALESCE(excluded.isin,         companies.isin),
                listing_date = COALESCE(excluded.listing_date, companies.listing_date)
                -- sector and industry intentionally NOT updated here:
                -- preserve any data filled by --sector / --fix-sectors / --enrich runs
        """, [(r["symbol"], r["company_name"], r["sector"], r["industry"],
               r["isin"], r["listing_date"]) for r in rows])
        con.close()

        symbols = [r["symbol"] for r in rows]
        print(f"   ✅  {len(symbols):,} companies loaded.\n", flush=True)
        return symbols

    except Exception as e:
        print(f"   ✗  Failed to load company list: {e}", flush=True)
        # Fall back to whatever we have in DB
        con = get_db()
        symbols = [r[0] for r in con.execute("SELECT symbol FROM companies").fetchall()]
        con.close()
        if symbols:
            print(f"   ↩  Using {len(symbols):,} companies already in DB.\n", flush=True)
            return symbols
        raise


# ══════════════════════════════════════════════════════════════════════════════
#  TABLE 2 — PRICES  (NSE Bhavcopy)
# ══════════════════════════════════════════════════════════════════════════════
def _bhav_urls(dt: datetime) -> list:
    """Generate all candidate Bhavcopy URLs for a given date (new + old formats)."""
    d    = dt.strftime("%Y%m%d")
    yyyy = dt.strftime("%Y")
    mon  = dt.strftime("%b").upper()
    dd   = dt.strftime("%d")
    urls = []
    for domain in ("archives.nseindia.com", "nsearchives.nseindia.com"):
        for seg in ("0000", "0001", "0002"):
            urls.append(
                f"https://{domain}/content/cm/"
                f"BhavCopy_NSE_CM_0_0_0_{d}_F_{seg}.csv.zip"
            )
    for domain in ("archives.nseindia.com", "nsearchives.nseindia.com"):
        urls.append(
            f"https://{domain}/content/historical/"
            f"EQUITIES/{yyyy}/{mon}/cm{dd}{mon}{yyyy}bhav.csv.zip"
        )
    return urls


def _parse_bhavcopy(raw_bytes: bytes, date_str: str) -> pd.DataFrame:
    z   = zipfile.ZipFile(io.BytesIO(raw_bytes))
    csv = z.read(z.namelist()[0]).decode("utf-8", errors="ignore")
    df  = pd.read_csv(io.StringIO(csv))
    df.columns = [c.strip().upper() for c in df.columns]

    if "SERIES" in df.columns:
        df = df[df["SERIES"].str.strip() == "EQ"]

    rename = {}
    for col in df.columns:
        cu = col.upper()
        if "SYMBOL" in cu:                         rename[col] = "SYMBOL"
        elif cu in ("OPEN",  "OPEN_PRICE"):        rename[col] = "OPEN"
        elif cu in ("HIGH",  "HIGH_PRICE"):        rename[col] = "HIGH"
        elif cu in ("LOW",   "LOW_PRICE"):         rename[col] = "LOW"
        elif cu in ("CLOSE", "CLOSE_PRICE"):       rename[col] = "CLOSE"
        elif cu in ("TOTTRDQTY","TTL_TRD_QNTY"):  rename[col] = "VOLUME"
    df = df.rename(columns=rename)

    needed = {"SYMBOL", "OPEN", "HIGH", "LOW", "CLOSE"}
    if not needed.issubset(df.columns):
        raise ValueError(f"Columns missing: {needed - set(df.columns)}")

    df["DATE"]   = date_str
    df["SYMBOL"] = df["SYMBOL"].str.strip().str.upper()
    if "VOLUME" not in df.columns:
        df["VOLUME"] = None
    return df[["SYMBOL","DATE","OPEN","HIGH","LOW","CLOSE","VOLUME"]].copy()


def download_one_date(dt: datetime):
    """
    Try all URL variants for one trading date with retry + polite delay.
    Returns (date_str, df|None).
    """
    date_str = dt.strftime("%Y-%m-%d")
    for url in _bhav_urls(dt):
        for attempt in range(3):  # retry up to 3 times per URL
            try:
                time.sleep(DOWNLOAD_DELAY)
                r = req.get(url, headers=_BHAV_HDR, timeout=30)
                if r.status_code == 429:       # rate limited — back off
                    time.sleep(5 * (attempt + 1))
                    continue
                if not r.ok:
                    break                       # 404 = not this URL format, try next
                df = _parse_bhavcopy(r.content, date_str)
                if len(df) > 0:
                    return date_str, df
                break
            except Exception:
                if attempt < 2:
                    time.sleep(2)
                continue
    return date_str, None  # holiday / not a trading day


def _df_to_rows(date_str: str, df) -> list:
    """Convert a bhavcopy DataFrame to a list of DB tuples."""
    rows = []
    for _, row in df.iterrows():
        try:
            vol = row.get("VOLUME")
            rows.append((
                str(row["SYMBOL"]),
                date_str,
                _sf(row.get("OPEN")),
                _sf(row.get("HIGH")),
                _sf(row.get("LOW")),
                _sf(row.get("CLOSE")),
                int(float(vol)) if vol is not None and str(vol) not in ("nan","None","") else None,
            ))
        except Exception:
            pass
    return rows


def build_price_history(years: int = PRICE_YEARS):
    """
    Download full price history using a write-queue pattern:
      - WORKERS download threads fetch bhavcopy ZIPs concurrently
      - 1 dedicated writer thread drains the queue and writes to DuckDB
    This avoids DuckDB concurrent-write errors and NSE rate-limit issues.
    """
    end_dt   = datetime.now()
    start_dt = end_dt - timedelta(days=365 * years + 30)

    con = get_db()
    fetched = {str(r[0]) for r in con.execute("SELECT date FROM fetched_dates").fetchall()}
    con.close()

    # Collect missing weekdays, newest-first (recent data appears first)
    dates_todo = []
    cur = end_dt
    while cur >= start_dt:
        if cur.weekday() < 5:
            ds = cur.strftime("%Y-%m-%d")
            if ds not in fetched:
                dates_todo.append(cur)
        cur -= timedelta(days=1)

    if not dates_todo:
        print("   ✅  Price history already up to date.", flush=True)
        return

    total      = len(dates_todo)
    write_q    = queue.Queue(maxsize=50)   # backpressure: pause downloaders if writer falls behind
    total_rows = 0
    done       = 0
    _SENTINEL  = object()

    print(f"\n📦  Downloading price history — {total:,} trading days ({years}yr)…", flush=True)
    print(f"   Workers: {WORKERS} download + 1 writer thread", flush=True)
    print("   (Polite pacing to avoid NSE rate limits — ~25-40 min for first run)\n", flush=True)

    # ── Single writer thread — only one thing ever writes to DuckDB ───────────
    def _writer():
        nonlocal total_rows
        con_w = get_db()
        while True:
            item = write_q.get()
            if item is _SENTINEL:
                con_w.close()
                write_q.task_done()
                break
            date_str, rows = item
            try:
                if rows:
                    con_w.executemany("""
                        INSERT OR REPLACE INTO prices
                        (symbol,date,open,high,low,close,volume)
                        VALUES (?,?,?,?,?,?,?)
                    """, rows)
                    total_rows += len(rows)
                con_w.execute(
                    "INSERT OR REPLACE INTO fetched_dates(date) VALUES(?)", [date_str]
                )
                con_w.commit()
            except Exception as e:
                pass
            write_q.task_done()

    writer_thread = threading.Thread(target=_writer, daemon=True)
    writer_thread.start()

    # ── Download threads ──────────────────────────────────────────────────────
    pbar = tqdm(total=total, unit="day", ncols=80)

    def _download_and_enqueue(dt):
        nonlocal done
        date_str, df = download_one_date(dt)
        rows = _df_to_rows(date_str, df) if df is not None else []
        write_q.put((date_str, rows))  # blocks if queue full (backpressure)
        done += 1
        pbar.update(1)
        pbar.set_postfix(rows=f"{total_rows:,}", q=write_q.qsize())

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = [ex.submit(_download_and_enqueue, dt) for dt in dates_todo]
        for f in as_completed(futs):
            try:
                f.result()
            except Exception:
                pass

    # Signal writer to stop, wait for it to finish flushing
    write_q.put(_SENTINEL)
    writer_thread.join()
    pbar.close()

    con = get_db()
    final_rows = con.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    con.close()
    print(f"\n   ✅  Price history complete — {final_rows:,} total price rows.\n", flush=True)


def clear_empty_fetched_dates():
    """
    Remove fetched_dates entries for dates that have no price rows in the DB.
    This happens when a bhavcopy URL format fails silently — the date gets
    marked as 'fetched' but no data was stored. Clearing allows a retry.
    """
    con = get_db()
    result = con.execute("""
        SELECT fd.date FROM fetched_dates fd
        LEFT JOIN prices p ON p.date = CAST(fd.date AS DATE)
        GROUP BY fd.date
        HAVING COUNT(p.symbol) = 0
        ORDER BY fd.date
    """).fetchall()
    empty_dates = [r[0] for r in result]
    if empty_dates:
        con.execute(f"""
            DELETE FROM fetched_dates
            WHERE date IN ({','.join(['?' for _ in empty_dates])})
        """, empty_dates)
        con.close()
        print(f"   🧹  Cleared {len(empty_dates):,} empty fetched_dates entries "
              f"({empty_dates[0]} → {empty_dates[-1]}) — these will be retried.", flush=True)
    else:
        con.close()
        print("   ✅  No empty fetched_dates found.", flush=True)
    return len(empty_dates)


def fill_recent_gap(from_date: str = "2024-07-06", to_date: str | None = None):
    """
    Fill the price gap between from_date and today using yfinance batch download.
    NSE archives stop at ~Jul 2024 for the old URL format; this bridges the gap.
    Downloads all NSE & BSE symbols in batches of 200 to avoid yfinance rate limits.
    BSE-only names are fetched via their .BO Yahoo ticker (NSE names via .NS).
    """
    try:
        import yfinance as yf
    except ImportError:
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet",
                               "--break-system-packages", "yfinance"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        import yfinance as yf

    con = get_db()
    symbols = [r[0] for r in con.execute("SELECT symbol FROM companies").fetchall()]
    if _SYMBOLS_FILE_LIST is not None:
        _want = set(_SYMBOLS_FILE_LIST)
        symbols = [s for s in symbols if s in _want]
    newest  = con.execute("SELECT MAX(date) FROM prices").fetchone()[0]
    # exchange/bse_code so BSE-only names fetch via .BO (Yahoo keys BSE by its
    # numeric scrip code, e.g. 500325.BO); NSE names stay on .NS.
    _meta = {}
    try:
        for _s, _ex, _bc in con.execute(
                "SELECT symbol, exchange, bse_code FROM companies").fetchall():
            _meta[_s] = ((_ex or "NSE"), _bc)
    except Exception:
        pass
    con.close()

    def _yahoo(sym: str) -> str:
        ex, bc = _meta.get(sym, ("NSE", None))
        if ex == "BSE":
            return f"{bc}.BO" if bc else f"{sym}.BO"
        return f"{sym}.NS"

    start = from_date
    # yfinance's `end` is EXCLUSIVE — end=today drops today's row, so prices
    # perpetually lagged one day. Use the bound+1 to make it inclusive.
    if to_date:
        end = (datetime.strptime(to_date, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    else:
        end = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    print(f"\n📡  yfinance gap-fill: {start} → {end} for {len(symbols):,} symbols…", flush=True)
    print("   (Downloads in batches of 200 — ~20-40 min)\n", flush=True)

    BATCH = 200
    total_rows = 0
    batches = [symbols[i:i+BATCH] for i in range(0, len(symbols), BATCH)]

    for b_idx, batch in enumerate(batches):
        tickers = [_yahoo(s) for s in batch]
        try:
            raw = yf.download(
                tickers, start=start, end=end,
                progress=False, group_by="ticker",
                auto_adjust=True, actions=False,
                threads=True
            )
            if raw.empty:
                continue

            rows = []
            for sym, ticker in zip(batch, tickers):
                try:
                    if len(batch) == 1:
                        df = raw
                    else:
                        df = raw[ticker] if ticker in raw.columns.get_level_values(0) else pd.DataFrame()
                    if df.empty:
                        continue
                    if isinstance(df.columns, pd.MultiIndex):
                        df.columns = df.columns.get_level_values(0)
                    df = df.dropna(subset=["Close"])
                    for dt, row in df.iterrows():
                        date_str = str(dt)[:10]
                        rows.append((
                            sym, date_str,
                            _sf(row.get("Open")),  _sf(row.get("High")),
                            _sf(row.get("Low")),   _sf(row.get("Close")),
                            int(row["Volume"]) if row.get("Volume") and not pd.isna(row["Volume"]) else None,
                        ))
                except Exception:
                    continue

            if rows:
                con = get_db()
                con.executemany("""
                    INSERT OR REPLACE INTO prices (symbol,date,open,high,low,close,volume)
                    VALUES (?,?,?,?,?,?,?)
                """, rows)
                con.close()
                total_rows += len(rows)

        except Exception as e:
            print(f"   Batch {b_idx+1} error: {e}", flush=True)

        pct = (b_idx + 1) * 100 // len(batches)
        print(f"   Batch {b_idx+1}/{len(batches)} ({pct}%) — {total_rows:,} rows added so far",
              flush=True)
        time.sleep(2)  # polite pause between batches

    con = get_db()
    final = con.execute("SELECT MAX(date) FROM prices").fetchone()[0]
    con.close()
    print(f"\n   ✅  Gap fill complete — {total_rows:,} new rows. Newest date: {final}\n",
          flush=True)
    _RESULT.update({"rows_fetched": total_rows, "rows_affected": total_rows, "newest_date": str(final)})


def update_prices_today():
    """Download only today's (and yesterday's) bhavcopy — for daily cron runs."""
    today = datetime.now()
    updated = 0
    for delta in (0, 1, 2):  # try today + 2 prior days in case of partial run
        dt = today - timedelta(days=delta)
        if dt.weekday() >= 5:
            continue
        date_str = dt.strftime("%Y-%m-%d")
        con = get_db()
        already = con.execute("SELECT 1 FROM fetched_dates WHERE date=?", [date_str]).fetchone()
        con.close()
        if already:
            continue
        date_str_out, df = download_one_date(dt)
        n = _save_price_df(date_str_out, df)
        if n:
            print(f"   ✅  {date_str}: {n:,} price rows added.", flush=True)
            updated += n
    if not updated:
        print("   ℹ️   No new price data today (market may be closed).", flush=True)


def _save_price_df(date_str: str, df) -> int:
    """Convert a bhavcopy DataFrame to DB rows and persist. Returns rows inserted."""
    if df is None:
        return 0
    rows = _df_to_rows(date_str, df)
    if not rows:
        return 0
    con = get_db()
    con.executemany("""
        INSERT OR REPLACE INTO prices (symbol, date, open, high, low, close, volume)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, rows)
    con.execute("INSERT OR REPLACE INTO fetched_dates(date) VALUES(?)", [date_str])
    con.close()
    return len(rows)


# ══════════════════════════════════════════════════════════════════════════════
#  TABLE 3 — FINANCIALS  (Screener.in scrape)
# ══════════════════════════════════════════════════════════════════════════════
def _parse_table_by_rows(table) -> tuple:
    """
    Parse a Screener.in financial table.
    Returns (headers: list[str], row_data: dict[label -> list[values]])
    Handles both <thead> and headerless tables robustly.
    """
    headers = []
    thead = table.find("thead")
    if thead:
        ths = thead.find_all(["th", "td"])
        if ths:
            headers = [h.get_text(strip=True) for h in ths[1:]]

    # Fallback: use first <tr> as headers if thead missing or empty
    all_rows = table.find_all("tr")
    skip_first = False
    if not headers and all_rows:
        cells = all_rows[0].find_all(["th", "td"])
        if cells:
            headers = [c.get_text(strip=True) for c in cells[1:]]
            skip_first = True

    row_data = {}
    for i, tr in enumerate(all_rows):
        if i == 0 and skip_first:
            continue
        cells = tr.find_all("td")
        if not cells:
            continue
        label = cells[0].get_text(strip=True).lower().strip()
        if not label:
            continue
        values = [_sf(c.get_text(strip=True).replace(",", "").replace("%", ""))
                  for c in cells[1:]]
        row_data[label] = values

    return headers, row_data


def _extract_value(row_data: dict, keys: list, idx: int):
    """Find first matching key in row_data and return value at index."""
    for k, vals in row_data.items():
        for key in keys:
            if key in k:
                return vals[idx] if idx < len(vals) else None
    return None


def _parse_year_from_header(hdr: str):
    """Parse 'Mar 2024', 'TTM', 'Mar 2025' → int year or None."""
    h = hdr.strip()
    if h.upper() == "TTM":
        return None
    # Remove month abbreviations and parse remaining number
    h = re.sub(r"[A-Za-z]+", "", h).strip()
    if h.isdigit() and 2000 <= int(h) <= 2035:
        return int(h)
    return None


def _classify_table(row_data: dict) -> str:
    """Determine table type from its row labels."""
    labels = " ".join(row_data.keys())
    # Require BOTH a revenue-like row AND a P&L-signal row so that KPI/segment
    # tables (e.g. "Number of showrooms (Sales outlets)") that merely contain the
    # word "sales" are NOT misread as the P&L and allowed to overwrite real data.
    has_rev = any(k in labels for k in ("sales", "net sales", "revenue from operations",
                                         "total revenue", "revenue"))
    has_pl  = any(k in labels for k in ("net profit", "profit before tax", "operating profit",
                                        "profit after tax", "expenses", "eps", "pbdit"))
    if has_rev and has_pl:
        return "pl_or_quarterly"
    if any(k in labels for k in ("total assets", "share capital", "reserves",
                                  "borrowings", "equity share")):
        return "bs"
    if any(k in labels for k in ("cash from operating", "operating activities",
                                  "cash from investing", "investing activities",
                                  "cash from financing", "net cash flow",
                                  "cash generated from operations")):
        return "cf"
    # Screener.in "Ratios" table — has per-share historical data (Book Value, EPS, Dividend %)
    # Not classifiable as P&L/BS/CF, but identified by "book value" row label.
    if "book value" in labels:
        return "ratios"
    return "unknown"


def _extract_sector_from_soup(soup) -> tuple:
    """
    Extract sector and industry from a Screener.in company page.
    Returns (sector, industry) strings or (None, None) if not found.

    Tries multiple patterns in order of reliability.
    """
    sector = None
    industry = None

    # Pattern 1: href links containing /screen/sector/ or /screen/industry/
    for a in soup.find_all("a", href=True):
        href = a["href"]
        text = a.get_text(strip=True)
        if not text or len(text) > 80:
            continue
        if "/screen/sector/" in href and sector is None:
            slug = href.strip("/").split("/")[-1]
            sector = text or slug.replace("-", " ").title()
        elif "/screen/industry/" in href and industry is None:
            slug = href.strip("/").split("/")[-1]
            industry = text or slug.replace("-", " ").title()

    # Pattern 2: Screener.in uses data-* attributes or breadcrumbs
    if sector is None:
        for el in soup.find_all(["span", "a", "div", "p"], class_=True):
            cls = " ".join(el.get("class", []))
            if "sector" in cls.lower() or "industry" in cls.lower():
                txt = el.get_text(strip=True)
                if txt and len(txt) < 80:
                    if sector is None and "sector" in cls.lower():
                        sector = txt
                    elif industry is None and "industry" in cls.lower():
                        industry = txt

    # Pattern 3: any text node that follows a "Sector:" or "Industry:" label
    if sector is None or industry is None:
        page_text = soup.get_text(" ", strip=True)
        import re
        m = re.search(r'Sector\s*[:\-–]\s*([A-Za-z &/\-,\.]{3,60})', page_text)
        if m and sector is None:
            sector = m.group(1).strip()
        m = re.search(r'Industry\s*[:\-–]\s*([A-Za-z &/\-,\.]{3,60})', page_text)
        if m and industry is None:
            industry = m.group(1).strip()

    # Pattern 4: meta description often contains "NSE: SYMBOL | SECTOR"
    if sector is None:
        meta = soup.find("meta", attrs={"name": "description"}) or \
               soup.find("meta", attrs={"property": "og:description"})
        if meta:
            content = meta.get("content", "")
            import re
            # Screener meta often: "TCS - Tata Consultancy Services ... | IT Services | NSE"
            parts = [p.strip() for p in content.split("|")]
            for p in parts:
                if p and len(p) < 60 and p.upper() != p and "NSE" not in p and "BSE" not in p:
                    if sector is None:
                        sector = p

    return sector, industry


def _blank_annual_rec(symbol: str, yr: int) -> dict:
    """Return a new blank annual record with all fields initialised to None."""
    return {
        "symbol":     symbol,
        "period":     "annual",
        "year":       yr,
        "quarter":    0,
        # --- existing fields ---
        "revenue":    None,
        "net_profit": None,
        "ebitda":     None,
        "operating_profit": None,
        "ebit":       None,
        "eps":        None,
        "assets":     None,
        "liabilities":None,
        "equity":     None,
        "debt":       None,
        # --- new valuation fields ---
        "operating_cash_flow":       None,
        "capital_expenditure":       None,
        "depreciation_amortisation": None,
        "shares_outstanding":        None,
        "cash_equivalents":          None,
        "profit_before_tax":         None,
        "tax_expense":               None,
        "book_value_per_share":      None,
        # --- extra Screener line items (previously only filled by the XBRL builder) ---
        "other_income":              None,
        "interest_expense":          None,
        "fixed_assets":              None,
        "investments_bs":            None,
        "equity_capital":            None,
        "reserves":                  None,
        "cwip":                      None,
        "investing_cf":              None,
        "cash_from_financing":       None,
        "net_cash_flow":             None,
        "free_cash_flow":            None,
        "dividend_payout_pct":       None,
    }


def _scrape_financials(symbol: str) -> dict:
    """
    Scrape annual + quarterly financials from Screener.in.
    Strategy: find ALL tables on the page, classify each by its row labels,
    and extract accordingly. No dependency on section IDs or heading text.

    Captures existing fields (revenue, net_profit, ebitda, eps, assets,
    liabilities, equity, debt) plus 7 new valuation fields:
      depreciation_amortisation  — from P&L
      profit_before_tax          — from P&L
      tax_expense                — computed as PBT − PAT
      operating_cash_flow        — from Cash Flow table
      capital_expenditure        — from Cash Flow table (investing CF proxy or D&A re-run)
      cash_equivalents           — from Balance Sheet
      shares_outstanding         — computed as net_profit * 1e7 / eps
    """
    result = {"annual": [], "quarterly": [], "sector": None, "industry": None}
    slugs  = [symbol, symbol.replace("&", "AND")]
    # Pick the source (consolidated vs standalone) with the MOST RECENT data, not
    # just the first that parses. A company that stopped reporting CONSOLIDATED
    # leaves a stale consolidated page (e.g. COLPAL froze at Mar 2010) while its
    # standalone page is current — the old "return on first data" captured the
    # stale one. Tie → consolidated (tried first) wins.
    best_annual, best_quarterly, best_year, best_set = [], [], -1, False

    for slug in slugs:
        for url in (
            f"https://www.screener.in/company/{slug}/consolidated/",
            f"https://www.screener.in/company/{slug}/",
        ):
            try:
                r = _screener_get(url)          # exponential backoff on 429/5xx/conn errors
                if r is None:
                    continue
                soup = BeautifulSoup(r.text, "lxml")
                annual_by_year = {}
                # Per-URL candidate (don't accumulate across consolidated/standalone).
                result["annual"] = []
                result["quarterly"] = []

                # Extract sector/industry from page links
                sec, ind = _extract_sector_from_soup(soup)
                if sec and result["sector"] is None:
                    result["sector"] = sec
                if ind and result["industry"] is None:
                    result["industry"] = ind

                for table in soup.find_all("table"):
                    headers, row_data = _parse_table_by_rows(table)
                    if not headers or not row_data:
                        continue

                    # Classify header pattern
                    # annual_hdrs: year-only ("2025") OR Mar-year ("Mar 2025") — India FY ends March
                    annual_hdrs = [
                        h for h in headers
                        if re.search(r'\b(19|20)\d{2}\b', h)
                        and not re.match(
                            r'^(Jan|Feb|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}$', h)
                    ]
                    quarter_hdrs = [
                        h for h in headers
                        if re.match(
                            r'^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}$', h)
                    ]
                    # Count non-March month-year headers — these are definitively quarterly
                    # (e.g. "Dec 2024", "Sep 2024", "Jun 2024").
                    # If a table has ≥2 non-March months it MUST be quarterly, even if it
                    # also has 3+ "Mar YYYY" entries (which previously caused misclassification).
                    non_mar_count = sum(
                        1 for h in headers
                        if re.match(
                            r'^(Jan|Feb|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}$', h)
                    )
                    ttype = _classify_table(row_data)

                    # ── Annual P&L ────────────────────────────────────────────
                    # Only treat as annual when there are NO non-March quarter headers.
                    # A quarterly table spanning 3 fiscal year-ends has 3 "Mar YYYY" entries
                    # but also has Dec/Sep/Jun entries → non_mar_count ≥ 2 → blocked here.
                    if len(annual_hdrs) >= 3 and ttype == "pl_or_quarterly" \
                            and non_mar_count < 2:
                        for i, hdr in enumerate(headers):
                            yr = _parse_year_from_header(hdr)
                            if yr is None:
                                continue
                            if yr not in annual_by_year:
                                annual_by_year[yr] = _blank_annual_rec(symbol, yr)
                            rec = annual_by_year[yr]
                            rec["revenue"]    = _extract_value(row_data,
                                ["sales", "net sales", "revenue from operations",
                                 "total revenue", "revenue"], i)
                            rec["net_profit"] = _extract_value(row_data,
                                ["net profit", "profit after tax", "pat",
                                 "profit for the year", "profit for period"], i)
                            rec["ebitda"]     = _extract_value(row_data,
                                ["operating profit", "financing profit",
                                 "ebitda", "ebit", "pbdit"], i)
                            rec["eps"]        = _extract_value(row_data,
                                ["eps in rs", "eps", "earnings per share", "basic eps"], i)
                            # New valuation fields from P&L
                            rec["depreciation_amortisation"] = _extract_value(row_data,
                                ["depreciation", "amortisation", "amortization",
                                 "depletion"], i)
                            rec["profit_before_tax"] = _extract_value(row_data,
                                ["profit before tax", "pbt", "earnings before tax",
                                 "profit before taxation"], i)
                            rec["other_income"] = _extract_value(row_data,
                                ["other income", "other operating income"], i)
                            rec["interest_expense"] = _extract_value(row_data,
                                ["interest", "finance cost", "finance costs",
                                 "interest expense"], i)
                            rec["dividend_payout_pct"] = _extract_value(row_data,
                                ["dividend payout", "dividend payout %",
                                 "dividend payout ratio"], i)
                            if any(v is not None for v in [rec["revenue"], rec["net_profit"]]):
                                # Only add to result list once (first encounter)
                                if rec not in result["annual"]:
                                    result["annual"].append(rec)

                    # ── Balance Sheet ─────────────────────────────────────────
                    elif len(annual_hdrs) >= 3 and ttype == "bs" \
                            and non_mar_count < 2:
                        for i, hdr in enumerate(headers):
                            yr = _parse_year_from_header(hdr)
                            if yr is None or yr not in annual_by_year:
                                continue
                            rec = annual_by_year[yr]
                            rec["assets"]      = _extract_value(row_data, ["total assets"], i)
                            rec["liabilities"] = _extract_value(row_data, ["total liabilities"], i)
                            # Equity: Screener.in labels vary across companies —
                            # try "Total Shareholders' Funds" / "Net Worth" / "Reserves"
                            rec["equity"] = _extract_value(row_data,
                                ["total shareholders' fund", "total shareholders fund",
                                 "shareholders' fund", "shareholders fund",
                                 "total shareholder fund",
                                 "shareholders equity", "total equity",
                                 "equity share capital", "net worth", "networth",
                                 "total stockholder", "total equity and liabilities",
                                 "stockholders equity"], i)
                            # If equity still not found, compute: share_capital + reserves
                            if rec["equity"] is None:
                                sc  = _extract_value(row_data,
                                    ["share capital", "equity share capital",
                                     "paid up capital"], i)
                                res = _extract_value(row_data,
                                    ["reserves", "reserves and surplus",
                                     "reserves & surplus"], i)
                                if sc is not None and res is not None:
                                    rec["equity"] = _sf(sc + res)
                                elif res is not None:
                                    rec["equity"] = res   # reserves alone as proxy
                            rec["debt"]        = _extract_value(row_data,
                                ["borrowings", "borrowing", "total debt",
                                 "long term borrowing", "total borrowings"], i)
                            # Cash equivalents from balance sheet
                            rec["cash_equivalents"] = _extract_value(row_data,
                                ["cash equivalents", "cash and cash equivalents",
                                 "cash & bank balances", "cash & equivalents",
                                 "cash and bank"], i)
                            rec["fixed_assets"] = _extract_value(row_data,
                                ["fixed assets", "net block", "net fixed assets",
                                 "property plant", "property, plant",
                                 "tangible assets"], i)
                            rec["investments_bs"] = _extract_value(row_data,
                                ["investments", "non current investments",
                                 "non-current investments"], i)
                            # Equity Capital / Reserves / CWIP — Screener top-level BS rows.
                            rec["equity_capital"] = _extract_value(row_data,
                                ["equity capital", "share capital",
                                 "equity share capital", "paid up capital"], i)
                            rec["reserves"] = _extract_value(row_data,
                                ["reserves", "reserves and surplus",
                                 "reserves & surplus"], i)
                            rec["cwip"] = _extract_value(row_data,
                                ["cwip", "capital work in progress",
                                 "capital work-in-progress", "work in progress"], i)
                            # Correct total equity = Equity Capital + Reserves
                            # (fixes the old bug where equity == Reserves only because
                            #  "Equity Capital" was not in the share-capital label list).
                            if rec["equity_capital"] is not None and rec["reserves"] is not None:
                                rec["equity"] = _sf(rec["equity_capital"] + rec["reserves"])
                            elif rec["equity"] is None and rec["reserves"] is not None:
                                rec["equity"] = rec["reserves"]

                    # ── Cash Flow ─────────────────────────────────────────────
                    elif len(annual_hdrs) >= 3 and ttype == "cf" \
                            and non_mar_count < 2:
                        for i, hdr in enumerate(headers):
                            yr = _parse_year_from_header(hdr)
                            if yr is None or yr not in annual_by_year:
                                continue
                            rec = annual_by_year[yr]
                            rec["operating_cash_flow"] = _extract_value(row_data,
                                ["cash from operating", "operating activities",
                                 "net cash from operating", "cash generated from operations",
                                 "net cash provided by operating"], i)
                            # Investing CF is typically negative when company is investing
                            # Store |investing CF| as a rough CapEx proxy when yfinance
                            # data is unavailable — real CapEx enrichment via --enrich flag
                            investing_cf = _extract_value(row_data,
                                ["cash from investing", "investing activities",
                                 "net cash from investing",
                                 "net cash used in investing"], i)
                            if investing_cf is not None:
                                rec["investing_cf"] = investing_cf
                                if rec["capital_expenditure"] is None:
                                    # Screener.in shows outflows as negative; CapEx is positive cost
                                    rec["capital_expenditure"] = _sf(abs(investing_cf))
                            rec["cash_from_financing"] = _extract_value(row_data,
                                ["cash from financing", "financing activities",
                                 "net cash from financing",
                                 "net cash used in financing"], i)
                            # Screener publishes Net Cash Flow and Free Cash Flow as
                            # computed rows — store them directly rather than re-deriving
                            # (avoids the OCF−|investingCF| proxy error).
                            rec["net_cash_flow"] = _extract_value(row_data,
                                ["net cash flow", "net cash inflow"], i)
                            rec["free_cash_flow"] = _extract_value(row_data,
                                ["free cash flow", "fcf"], i)

                    # ── Screener.in Ratios table (Book Value, EPS per share, etc.) ──
                    elif len(annual_hdrs) >= 3 and ttype == "ratios" \
                            and non_mar_count < 2:
                        for i, hdr in enumerate(headers):
                            yr = _parse_year_from_header(hdr)
                            if yr is None or yr not in annual_by_year:
                                continue
                            rec = annual_by_year[yr]
                            bv = _extract_value(row_data,
                                ["book value", "book value per share", "bvps",
                                 "bookvalue"], i)
                            if bv is not None:
                                rec["book_value_per_share"] = bv

                    # ── Quarterly P&L — requires ≥2 non-March months ─────────
                    elif len(quarter_hdrs) >= 3 and ttype == "pl_or_quarterly" \
                            and non_mar_count >= 2:
                        for i, hdr in enumerate(headers):
                            try:
                                dt_q  = pd.to_datetime(hdr, format="%b %Y")
                                month = dt_q.month
                                qtr   = {3: 4, 6: 1, 9: 2, 12: 3}.get(month, None)
                                yr    = dt_q.year if month >= 4 else dt_q.year - 1
                            except Exception:
                                continue
                            rec_q = {
                                "symbol":     symbol,
                                "period":     "quarterly",
                                "year":       yr,
                                "quarter":    qtr,
                                "revenue":    _extract_value(row_data,
                                    ["sales", "net sales", "revenue from operations",
                                     "total revenue", "revenue"], i),
                                "net_profit": _extract_value(row_data,
                                    ["net profit", "profit after tax", "pat",
                                     "profit for"], i),
                                "ebitda":     None,
                                "operating_profit": None, "ebit": None,
                                "eps":        _extract_value(row_data,
                                    ["eps in rs", "eps", "earnings per share", "basic eps"], i),
                                "assets": None, "liabilities": None,
                                "equity": None, "debt": None,
                                # Valuation fields — not applicable for quarterly records
                                "operating_cash_flow": None, "capital_expenditure": None,
                                "depreciation_amortisation": None, "shares_outstanding": None,
                                "cash_equivalents": None, "profit_before_tax": None,
                                "tax_expense": None, "book_value_per_share": None,
                            }
                            if any(v is not None for v in
                                   [rec_q["revenue"], rec_q["net_profit"], rec_q["eps"]]):
                                result["quarterly"].append(rec_q)

                # ── Post-processing: derived fields ───────────────────────────
                # Detect financial companies once (banks/NBFC/insurance report
                # "Financing Profit" instead of Operating Profit; EBITDA/EBIT are
                # not meaningful for them, so we leave their figures untouched).
                _sec = f"{result.get('sector') or ''} {result.get('industry') or ''}".lower()
                _is_fin = any(k in _sec for k in
                              ("bank", "financ", "nbfc", "insurance",
                               "capital market", "broking", "asset management"))
                for yr, rec in annual_by_year.items():
                    # tax_expense = PBT − PAT  (both in ₹ Cr)
                    pbt = rec.get("profit_before_tax")
                    pat = rec.get("net_profit")
                    if pbt is not None and pat is not None:
                        rec["tax_expense"] = _sf(pbt - pat)

                    # EBITDA / EBIT correction.
                    # `ebitda` currently holds Screener's "Operating Profit"
                    # (Sales − Expenses, i.e. BEFORE depreciation & other income).
                    # Re-map to the standard / Yahoo-matched convention:
                    #   operating_profit = Sales − Expenses   (Screener "Operating Profit")
                    #   EBITDA           = operating_profit + Other Income   (≈ Yahoo EBITDA)
                    #   EBIT             = EBITDA − Depreciation & Amortisation
                    op = rec.get("ebitda")            # = Screener Operating Profit
                    rec["operating_profit"] = op
                    if op is not None and not _is_fin:
                        oi = rec.get("other_income") or 0.0
                        rec["ebitda"] = _sf(op + oi)
                        da = rec.get("depreciation_amortisation")
                        if da is not None:
                            rec["ebit"] = _sf(rec["ebitda"] - da)
                    # Financial companies: keep `ebitda` as Financing Profit,
                    # operating_profit mirrors it, EBIT stays None (not applicable).

                    # shares_outstanding derived from EPS × Net Profit
                    # EPS (₹/share), net_profit (₹ Cr = × 1e7 ₹)
                    # shares = net_profit_crores × 1e7 ÷ eps
                    eps = rec.get("eps")
                    if pat is not None and eps is not None and eps != 0:
                        rec["shares_outstanding"] = _sf(pat * 1e7 / eps, nd=0)

                    # book_value_per_share fallback: if not scraped from Ratios table,
                    # compute from equity (₹ Cr) and shares_outstanding (count)
                    # equity × 1e7 converts Crores → ₹; divide by shares → ₹ per share
                    if rec.get("book_value_per_share") is None:
                        eq = rec.get("equity")
                        sh = rec.get("shares_outstanding")
                        if eq is not None and sh is not None and sh > 0:
                            rec["book_value_per_share"] = _sf(eq * 1e7 / sh)

                # Keep this source if it's the most recent seen so far (by latest
                # annual/quarterly year). Don't return early — a later URL may be
                # fresher (stale-consolidated vs current-standalone).
                _yrs = [a["year"] for a in result["annual"] if a.get("year")] \
                     + [q["year"] for q in result["quarterly"] if q.get("year")]
                _myr = max(_yrs) if _yrs else -1
                if (result["annual"] or result["quarterly"]) and (not best_set or _myr > best_year):
                    best_set, best_year = True, _myr
                    best_annual = list(result["annual"])
                    best_quarterly = list(result["quarterly"])

            except Exception:
                continue

    if best_set:
        result["annual"] = best_annual
        result["quarterly"] = best_quarterly
    return result


# ── Conditional-trigger plumbing (Data-Ops Phase 3) ──────────────────────────
import json as _json
import atexit as _atexit

_MERGE_MODE = "coalesce"        # overwrite | append | coalesce (financials upsert)
_SYMBOLS_FILE_LIST = None       # explicit symbol subset from --symbols-file (or None = all)
_RESULT: dict = {}              # job stats → written to --result-json at exit
_RESULT_COMPANIES: list = []    # per-symbol outcomes [{symbol,status,rows,error}] for the admin detail
_RESULT_COMPANIES_CAP = 2000    # cap stored per-company rows (avoid huge result JSON)
_RESULT_JSON_PATH = None


def _record_company(symbol: str, status: str, rows: int = 0, error: str | None = None):
    """Record one symbol's outcome for the Data-Ops run detail (Companies table).
    status: 'ok' | 'none' (fetched, no data) | 'failed'. Capped to keep the result small."""
    if len(_RESULT_COMPANIES) < _RESULT_COMPANIES_CAP:
        e = {"symbol": symbol, "status": status}
        if rows:
            e["rows"] = rows
        if error:
            e["error"] = str(error)[:200]
        _RESULT_COMPANIES.append(e)


# ── Per-datum fetch provenance (Data Health DH1) ──────────────────────────────
# Every per-(symbol, data_type, period) fetch ATTEMPT is recorded so the unified
# completeness view can show "last tried <when> via <api>/<source>, status <…>".
# Buffered in-process and bulk-UPSERTed to the shared-cache Postgres `fetch_provenance`
# at exit (one connection, not one per symbol). Best-effort — never fails the data job.
_PROV_BUFFER: list = []


def _record_provenance(symbol: str, data_type: str, period: str,
                       source: str, api: str, status: str, rows: int = 0):
    _PROV_BUFFER.append({
        "symbol": symbol, "data_type": data_type, "period": period,
        "source": source, "api": api, "status": status, "rows": rows,
        "run_id": _RUN_ID, "attempted_at": datetime.now(),
    })


def _flush_provenance():
    if not _PROV_BUFFER or _get_cache_engine is None:
        return
    try:
        from sqlalchemy import text   # type: ignore
        eng = _get_cache_engine()
        with eng.begin() as cx:
            cx.execute(text("""
                INSERT INTO fetch_provenance
                    (symbol, data_type, period, source, api, status, rows, run_id, attempted_at)
                VALUES (:symbol,:data_type,:period,:source,:api,:status,:rows,:run_id,:attempted_at)
                ON CONFLICT (symbol, data_type, period) DO UPDATE SET
                    source=EXCLUDED.source, api=EXCLUDED.api, status=EXCLUDED.status,
                    rows=EXCLUDED.rows, run_id=EXCLUDED.run_id, attempted_at=EXCLUDED.attempted_at
            """), _PROV_BUFFER)
        print(f"🧬  provenance: recorded {len(_PROV_BUFFER)} fetch attempt(s)", flush=True)
    except Exception as e:  # noqa: BLE001 — provenance is best-effort
        print(f"   provenance flush skipped: {e}", flush=True)
_RUN_ID = None                  # Data-Ops run id (--run-id) for batch change-logging
_CL_BUFFER: list = []           # accumulated overwrite entries → flushed at exit

try:
    import changelog as _changelog   # repo-root sibling (S3 + Postgres change-log)
except Exception:
    _changelog = None

# Resolve the shared-cache engine at MODULE LOAD (when __file__ is valid) so the
# atexit provenance flush never references __file__ during interpreter shutdown
# (it gets cleared → NameError). Captured as a module global for _flush_provenance.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "era-server"))
    from db.engine import get_cache_engine as _get_cache_engine   # type: ignore
except Exception:
    _get_cache_engine = None


def _flush_changelog():
    """Write any buffered batch overwrites to the change-log (S3 CSV + Postgres)."""
    if _RUN_ID and _CL_BUFFER and _changelog is not None:
        s3 = _changelog.write_changelog_csv(_CL_BUFFER, _RUN_ID)
        _changelog.mirror_to_postgres(_CL_BUFFER, _RUN_ID, s3)
        print(f"📝  change-log: {len(_CL_BUFFER)} overwrite(s) recorded ({s3})", flush=True)

# financials data columns (the UPDATE set), in INSERT order after the 4-col PK.
_FIN_PK = ["symbol", "period", "year", "quarter"]
_FIN_COLS = [
    "revenue", "net_profit", "ebitda", "eps", "assets", "liabilities", "equity", "debt",
    "operating_cash_flow", "capital_expenditure", "depreciation_amortisation", "shares_outstanding",
    "cash_equivalents", "profit_before_tax", "tax_expense", "book_value_per_share",
    "other_income", "interest_expense", "fixed_assets", "investments_bs", "investing_cf",
    "cash_from_financing", "net_cash_flow", "free_cash_flow", "dividend_payout_pct",
    "operating_profit", "ebit", "equity_capital", "reserves", "cwip",
]


def _resolve_universe(loader=load_companies):
    """The explicit --symbols-file subset if given, else the full loader() universe."""
    if _SYMBOLS_FILE_LIST is not None:
        return list(_SYMBOLS_FILE_LIST)
    return loader()


def _write_result():
    if _RESULT_JSON_PATH and (_RESULT or _RESULT_COMPANIES):
        try:
            out = dict(_RESULT)
            if _RESULT_COMPANIES:
                out["companies"] = _RESULT_COMPANIES
                out["companies_capped"] = len(_RESULT_COMPANIES) >= _RESULT_COMPANIES_CAP
            with open(_RESULT_JSON_PATH, "w") as fh:
                _json.dump(out, fh)
        except Exception:
            pass


def _financials_upsert_sql(mode: str) -> str:
    cols = ", ".join(_FIN_PK + _FIN_COLS)
    ph = ", ".join(["?"] * (len(_FIN_PK) + len(_FIN_COLS)))
    if mode == "append":
        # keep existing rows untouched; only insert genuinely new (symbol,period,year,quarter)
        conflict = "ON CONFLICT (symbol, period, year, quarter) DO NOTHING"
    elif mode == "overwrite":
        sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in _FIN_COLS)
        conflict = f"ON CONFLICT (symbol, period, year, quarter) DO UPDATE SET {sets}"
    else:  # coalesce (default + zero-regression): never blank good data with a null re-scrape
        sets = ", ".join(f"{c} = COALESCE(EXCLUDED.{c}, financials.{c})" for c in _FIN_COLS)
        conflict = f"ON CONFLICT (symbol, period, year, quarter) DO UPDATE SET {sets}"
    return f"INSERT INTO financials ({cols}) VALUES ({ph}) {conflict}"


def save_financials(symbol: str, data: dict, merge_mode: str | None = None):
    """
    Upsert financial records. merge_mode (default from --merge-mode, else 'coalesce'):
      - coalesce  : update a column only if the new value is NOT NULL (never blanks
                    good data with a null re-scrape). DEFAULT — current behaviour.
      - overwrite : update every column to the new value (incl. nulls).
      - append    : insert only brand-new (symbol,period,year,quarter); keep existing.
    """
    con = get_db()
    all_records = data.get("annual", []) + data.get("quarterly", [])
    if not all_records:
        con.close()
        return 0
    mode = merge_mode or _MERGE_MODE or "coalesce"
    # Batch change-log: in overwrite mode, snapshot existing rows first and record
    # any cell that clobbers good data (so cron/bulk overwrites are revertible too).
    # coalesce/append never overwrite good data, so there's nothing to log.
    if _RUN_ID and mode == "overwrite" and _changelog is not None:
        for r in all_records:
            ex = con.execute(
                "SELECT " + ", ".join(_FIN_COLS) + " FROM financials "
                "WHERE symbol=? AND period=? AND year=? AND quarter=?",
                [r["symbol"], r["period"], r["year"], r["quarter"]]).fetchone()
            if not ex:
                continue
            for i, col in enumerate(_FIN_COLS):
                old, new = ex[i], r.get(col)
                if _changelog.should_log(old, new):
                    _CL_BUFFER.append({
                        "table_name": "financials",
                        "pk_json": _json.dumps({"symbol": r["symbol"], "period": r["period"],
                                                "year": r["year"], "quarter": r["quarter"]}),
                        "column_name": col, "old_value": old, "new_value": new})
    rows = [tuple([r["symbol"], r["period"], r["year"], r["quarter"]]
                  + [r.get(c) for c in _FIN_COLS]) for r in all_records]
    con.executemany(_financials_upsert_sql(mode), rows)
    con.close()
    return len(all_records)


def build_financials(symbols: list, batch_size: int = 50, force: bool = False,
                     delay: float | None = None):
    """
    Scrape Screener.in for every symbol. ~1-2s per company → 2-4 hrs for 2000.
    Checkpoints every 50 companies so you can resume if interrupted.

    force=True  — re-scrape all symbols even if they already have records in DB.
                  Required when adding new columns (e.g. after --enrich migration).
    """
    # Which symbols already have financials?
    if not force:
        con = get_db()
        done_syms = {r[0] for r in con.execute(
            "SELECT DISTINCT symbol FROM financials WHERE period='annual'"
        ).fetchall()}
        con.close()
        todo = [s for s in symbols if s not in done_syms]
    else:
        todo = list(symbols)

    if not todo:
        print("   ✅  Financials already loaded for all companies.", flush=True)
        return

    print(f"\n📊  Scraping financials — {len(todo):,} companies…", flush=True)
    if force:
        print("   (force=True: re-scraping all to capture new valuation fields)", flush=True)
    print(f"   (Estimated time: {len(todo) * SCRAPE_DELAY / 3600:.1f}–{len(todo) * SCRAPE_DELAY * 2 / 3600:.1f} hrs)\n", flush=True)

    success = fail = sector_filled = 0
    pbar = tqdm(todo, unit="co", ncols=80)
    for sym in pbar:
        try:
            data = _scrape_financials(sym)
            n = save_financials(sym, data)
            if n:
                success += 1
                _record_company(sym, "ok", rows=n)
                _record_provenance(sym, "financials", "all", "screener", "screener.in", "ok", n)
            else:
                fail += 1
                _record_company(sym, "none")
                _record_provenance(sym, "financials", "all", "screener", "screener.in", "empty", 0)
            # Backfill sector / industry into companies table if found
            if data.get("sector") or data.get("industry"):
                con = get_db()
                con.execute("""
                    UPDATE companies
                    SET sector   = COALESCE(sector,   ?),
                        industry = COALESCE(industry, ?)
                    WHERE symbol = ?
                """, [data.get("sector"), data.get("industry"), sym])
                con.close()
                sector_filled += 1
            pbar.set_postfix(ok=success, fail=fail, sec=sector_filled)
        except Exception as e:  # noqa: BLE001
            fail += 1
            _record_company(sym, "failed", error=str(e))
            _record_provenance(sym, "financials", "all", "screener", "screener.in", "failed", 0)
        # Throttle: configurable delay + jitter (chunked refresh passes a larger
        # value to stay well under Screener's rate limit on bulk runs).
        _d = SCRAPE_DELAY if delay is None else delay
        time.sleep(_d + random.random() * 0.5)

    print(f"\n   ✅  Financials done — {success:,} companies with data, {fail:,} with none, "
          f"{sector_filled:,} with sector filled.\n", flush=True)
    _RESULT.update({"companies_ok": success, "companies_none": fail,
                    "rows_affected": success, "merge_mode": _MERGE_MODE})


# Attempts ledger for the chunked refresh — symbol → last-attempt ISO date.
# Lets a nightly run pick up where the last left off and avoid re-hammering
# companies that genuinely can't advance (re-tried only every --max-age-days).
_REFRESH_LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "refresh_attempts.json")


def refresh_financials_chunked(chunk_size: int = 400, delay: float = 2.5,
                               cutoff_year: int | None = None,
                               max_age_days: int = 10,
                               include_uncapped: bool = False) -> dict:
    """Throttled, resumable bulk re-scrape — designed to refresh the whole
    universe to its latest FY over several nights WITHOUT tripping Screener's
    rate limit / IP block.

    Each run re-scrapes up to `chunk_size` companies whose latest annual year is
    below `cutoff_year` (default = current Indian FY), **most-behind first**, that
    haven't been attempted in the last `max_age_days`. A larger `delay` (+jitter)
    keeps throughput low; `_screener_get`'s backoff handles any transient 429/5xx.
    Companies that advance to the latest FY drop out of the target naturally;
    unrecoverable ones are retried at most once per `max_age_days`.

    Run with the API stopped (it needs the DuckDB write lock). Returns a summary.
    """
    import json as _json
    today = datetime.now().date()
    cur_fy = today.year if today.month >= 4 else today.year - 1
    cutoff = cur_fy if cutoff_year is None else cutoff_year

    try:
        with open(_REFRESH_LEDGER) as fh:
            ledger = _json.load(fh)
    except Exception:
        ledger = {}
    stale_before = (today - timedelta(days=max_age_days)).isoformat()

    cap_clause = "" if include_uncapped else "AND co.cap_category IS NOT NULL"
    con = get_db()
    rows = con.execute(f"""
        SELECT co.symbol, MAX(f.year) AS my
        FROM companies co
        JOIN financials f ON f.symbol = co.symbol AND f.quarter = 0
        WHERE co.symbol IN (
            SELECT DISTINCT symbol FROM prices
            WHERE date >= CURRENT_DATE - INTERVAL 400 DAY
        ) {cap_clause}
        GROUP BY co.symbol
        HAVING MAX(f.year) < ?
        ORDER BY MAX(f.year) ASC, co.symbol
    """, [cutoff]).fetchall()
    con.close()

    target = [s for s, _my in rows]
    eligible = [s for s in target if ledger.get(s, "0000-00-00") < stale_before]
    chunk = eligible[:chunk_size]

    print(f"🧩  Chunked refresh → FY{cutoff}: {len(target)} below cutoff, "
          f"{len(eligible)} eligible (idle ≥{max_age_days}d), doing {len(chunk)} "
          f"this run @ {delay}s/req.", flush=True)
    if not chunk:
        print("   nothing to do this run.", flush=True)
        return {"target": len(target), "eligible": 0, "done": 0, "pending": 0}

    init_db()
    build_financials(chunk, force=True, delay=delay)
    populate_sector_benchmarks()

    now_iso = today.isoformat()
    for s in chunk:
        ledger[s] = now_iso
    try:
        with open(_REFRESH_LEDGER, "w") as fh:
            _json.dump(ledger, fh)
    except Exception as e:
        print(f"   ⚠️  could not write {_REFRESH_LEDGER}: {e}", flush=True)

    pending = len(eligible) - len(chunk)
    print(f"   ✅  chunk done ({len(chunk)}); ~{pending} eligible still pending "
          f"(+ {len(target) - len(eligible)} attempted recently).", flush=True)
    _RESULT.update({"target": len(target), "eligible": len(eligible),
                    "done": len(chunk), "rows_affected": len(chunk), "pending": pending})
    return {"target": len(target), "eligible": len(eligible),
            "done": len(chunk), "pending": pending}


# ══════════════════════════════════════════════════════════════════════════════
#  VALUATION ENRICHMENT  (yfinance CapEx + sector benchmarks)
# ══════════════════════════════════════════════════════════════════════════════
def build_cash_from_yfinance(symbols: list):
    """
    Populate cash_equivalents in financials using yfinance balance sheet data.
    yf.Ticker(sym).balance_sheet returns multi-year cash rows.
    Rows searched: 'Cash And Cash Equivalents', 'Cash Cash Equivalents And Short Term Investments'.
    Values are in raw INR — divided by 1e7 to get ₹ Cr.
    Only fills NULL rows; does not overwrite existing values.
    ~0.5s/ticker → ~20-30 min for 2,364 symbols.
    """
    try:
        import yfinance as yf
    except ImportError:
        import subprocess
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--quiet",
             "--break-system-packages", "yfinance"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        import yfinance as yf

    print(f"\n💰  Fetching cash equivalents via yfinance — {len(symbols):,} symbols…", flush=True)
    print("   (Fills NULL cash_equivalents from yfinance balance sheet — ~20-30 min)\n",
          flush=True)

    filled = skipped = errors = 0
    pbar = tqdm(symbols, unit="co", ncols=80)

    _CASH_ROWS = [
        "cash and cash equivalents",
        "cash cash equivalents and short term investments",
        "cash equivalents",
        "cash and short term investments",
    ]

    # Resolve exchange + bse_code so BSE-only names use .BO (not .NS).
    # The old code hardcoded sym+".NS", which never resolves a BSE-only
    # ticker → every BSE row stayed NULL. Pick the suffix per exchange.
    _meta = {}
    try:
        _c = get_db()
        for _s, _ex, _bc in _c.execute(
                "SELECT symbol, exchange, bse_code FROM companies").fetchall():
            _meta[_s] = (_ex or "NSE", _bc)
        _c.close()
    except Exception:
        pass

    for sym in pbar:
        try:
            _ex, _bc = _meta.get(sym, ("NSE", None))
            if _ex == "BSE":
                cands = ([f"{_bc}.BO"] if _bc else []) + [f"{sym}.BO", f"{sym}.NS"]
            else:
                cands = [f"{sym}.NS"]

            # ── Multi-year cash from balance sheet ─────────────────────────
            try:
                bs = None
                for _tkr in cands:
                    try:
                        _b = yf.Ticker(_tkr).balance_sheet
                        if _b is not None and not _b.empty:
                            bs = _b
                            break
                    except Exception:
                        continue
                if bs is None or bs.empty:
                    skipped += 1
                    time.sleep(0.3)
                    continue

                # Find the cash row (case-insensitive)
                cash_row = None
                for idx in bs.index:
                    if any(k in str(idx).lower() for k in _CASH_ROWS):
                        cash_row = bs.loc[idx]
                        break

                if cash_row is None:
                    skipped += 1
                    time.sleep(0.3)
                    continue

                con = get_db()
                updates = 0
                for col_dt, val in cash_row.items():
                    try:
                        import math
                        if val is None or (isinstance(val, float) and math.isnan(val)):
                            continue
                        cash_val = _sf(float(val) / 1e7, nd=2)   # raw ₹ → ₹ Cr
                        if cash_val is None or cash_val < 0:
                            continue
                        fy_dt = pd.to_datetime(col_dt)
                        # The financials table labels each annual row by the period-END
                        # calendar year (Screener "Mar 2026"→2026, "Dec 2025"→2025, via
                        # _parse_year_from_header). yfinance balance-sheet columns are also
                        # period-END dates, so the fiscal year is simply the date's calendar
                        # year — correct for March, December, September year-ends alike.
                        # (Previous `month>=4 ? year : year-1` was one year low for every
                        #  March-year-end company, so this function never filled them.)
                        fy_yr = fy_dt.year
                        con.execute("""
                            UPDATE financials
                            SET cash_equivalents = ?
                            WHERE symbol=? AND period='annual' AND year=?
                              AND cash_equivalents IS NULL
                        """, [cash_val, sym, fy_yr])
                        updates += 1
                    except Exception:
                        pass
                con.close()
                if updates:
                    filled += updates
                else:
                    skipped += 1

            except Exception:
                skipped += 1

            pbar.set_postfix(filled=filled, skip=skipped, err=errors)
            time.sleep(0.4)

        except Exception:
            errors += 1

    print(f"\n   ✅  Cash fill done — {filled:,} year-records filled, "
          f"{skipped:,} skipped, {errors:,} errors.\n", flush=True)


def build_cash_from_screener(symbols: list):
    """
    Fill NULL cash_equivalents from Screener's 'Other Assets' schedule endpoint.

    Screener hides 'Cash Equivalents' inside the collapsed 'Other Assets +' group,
    so it is NOT in the page HTML — but this AJAX endpoint returns it:
        /api/company/{id}/schedules/?parent=Other+Assets&section=balance-sheet[&consolidated=true]
    Works for NSE and BSE (BSE companies use their bse_code as the Screener slug),
    so it closes the BSE cash gap that yfinance .BO cannot.

    Non-destructive: only fills annual rows where cash_equivalents IS NULL.
    Uses the same consolidated/standalone basis as the page that resolved the id.
    """
    meta = {}
    try:
        c = get_db()
        for s, ex, bc in c.execute(
                "SELECT symbol, exchange, bse_code FROM companies").fetchall():
            meta[s] = (ex or "NSE", bc)
        c.close()
    except Exception:
        pass

    ajx = {**_SCR_HDR, "X-Requested-With": "XMLHttpRequest"}
    CASH_KEYS = ("cash equivalents", "cash and cash equivalents",
                 "cash & equivalents", "cash & bank balances", "cash and bank")

    print(f"\n💰  Screener cash schedule — {len(symbols):,} symbols…", flush=True)
    filled = skipped = errors = 0
    pbar = tqdm(symbols, unit="co", ncols=80)
    for sym in pbar:
        try:
            ex, bc = meta.get(sym, ("NSE", None))
            slug = str(bc) if (ex == "BSE" and bc) else sym

            # Resolve Screener's numeric company id from the page (prefer consolidated)
            cid = None; used_cons = True; purl = None
            for cons in (True, False):
                purl = f"https://www.screener.in/company/{slug}/" + ("consolidated/" if cons else "")
                pr = req.get(purl, headers=_SCR_HDR, timeout=20)
                if not pr.ok:
                    continue
                m = re.search(r"/api/company/(\d+)/", pr.text)
                if m:
                    cid = m.group(1); used_cons = cons; break
            if not cid:
                skipped += 1; time.sleep(0.4); continue

            surl = (f"https://www.screener.in/api/company/{cid}/schedules/"
                    f"?parent=Other+Assets&section=balance-sheet"
                    + ("&consolidated=true" if used_cons else ""))
            sr = req.get(surl, headers={**ajx, "Referer": purl}, timeout=20)
            if not sr.ok:
                skipped += 1; time.sleep(0.4); continue

            data = sr.json()
            cashrow = None
            for k, v in data.items():
                if str(k).strip().lower() in CASH_KEYS:
                    cashrow = v; break
            if not cashrow:
                skipped += 1; time.sleep(0.4); continue

            con = get_db(); updates = 0
            for hdr, val in cashrow.items():
                yr = _parse_year_from_header(hdr)
                if yr is None:
                    continue
                try:
                    cval = _sf(float(str(val).replace(",", "").strip()))
                except (TypeError, ValueError):
                    continue
                if cval is None:
                    continue
                con.execute("""
                    UPDATE financials SET cash_equivalents=?
                    WHERE symbol=? AND period='annual' AND year=?
                      AND cash_equivalents IS NULL
                """, [cval, sym, yr])
                updates += 1
            con.close()
            if updates:
                filled += updates
            else:
                skipped += 1
            pbar.set_postfix(filled=filled, skip=skipped, err=errors)
            time.sleep(0.5)
        except Exception:
            errors += 1

    print(f"\n   ✅  Screener cash done — {filled:,} year-cells written, "
          f"{skipped:,} skipped, {errors:,} errors.\n", flush=True)


def build_capex_from_screener(symbols: list, meta: dict = None,
                              out_file: str = "capex.jsonl",
                              done_file: str = "capex_done.txt"):
    """
    Scrape Screener's REAL capex line — 'Fixed assets purchased' inside the
    'Cash from Investing Activity' schedule (/api/company/{id}/schedules/) — and
    APPEND results to a JSONL file (no DB writes), so era-api can stay UP during
    the long throttled run. A separate quick loader applies the JSONL to the DB.

    Replaces the old wrong capex sources (|investing CF| proxy, year-shifted
    yfinance capex, ΔFixedAssets+D&A reconstruction). Screener 'Fixed assets
    purchased' == Yahoo 'Capital Expenditure' (gross PP&E), stored positive ₹ Cr.

    Resilient: keep-alive Session, exponential backoff on 429/5xx, and a done-file
    so re-runs resume (Screener rate-limits per IP → converges over passes).
    Pass `meta` (symbol→(exchange, bse_code)) built from a read-only connection so
    no write lock is taken; if None it falls back to get_db().
    """
    import os, random, json
    sess = req.Session()
    ajx = {**_SCR_HDR, "X-Requested-With": "XMLHttpRequest"}
    CAPEX_KEYS = ("fixed assets purchased", "purchase of fixed assets",
                  "purchase of property", "addition to fixed assets",
                  "capital expenditure", "purchase of ppe")

    if meta is None:
        meta = {}
        try:
            c = get_db()
            for s, ex, bc in c.execute(
                    "SELECT symbol, exchange, bse_code FROM companies").fetchall():
                meta[s] = (ex or "NSE", bc)
            c.close()
        except Exception:
            pass

    done = set()
    if done_file and os.path.exists(done_file):
        done = set(open(done_file).read().split())
    todo = [s for s in symbols if s not in done]
    print(f"\n🏗️   Screener capex schedule — {len(todo):,} to do "
          f"({len(done):,} already done)…", flush=True)

    def _get(url, headers, tries=4):
        delay = 1.0
        for _ in range(tries):
            try:
                r = sess.get(url, headers=headers, timeout=25)
                if r.status_code == 200:
                    return r
                if r.status_code in (429, 502, 503):
                    time.sleep(delay + random.random()); delay *= 2; continue
                return None
            except Exception:
                time.sleep(delay + random.random()); delay *= 2
        return None

    filled = skipped = errors = 0
    pbar = tqdm(todo, unit="co", ncols=80)
    ofh = open(out_file, "a")
    dfh = open(done_file, "a") if done_file else None
    for sym in pbar:
        try:
            ex, bc = meta.get(sym, ("NSE", None))
            slug = str(bc) if (ex == "BSE" and bc) else sym
            cid = None; used_cons = True; purl = None
            for cons in (True, False):
                purl = f"https://www.screener.in/company/{slug}/" + ("consolidated/" if cons else "")
                pr = _get(purl, _SCR_HDR)
                if pr is None:
                    continue
                m = re.search(r"/api/company/(\d+)/", pr.text)
                if m:
                    cid = m.group(1); used_cons = cons; break
            if not cid:
                skipped += 1
            else:
                surl = (f"https://www.screener.in/api/company/{cid}/schedules/"
                        f"?parent=Cash+from+Investing+Activity&section=cash-flow"
                        + ("&consolidated=true" if used_cons else ""))
                sr = _get(surl, {**ajx, "Referer": purl})
                row = None
                if sr is not None:
                    try:
                        data = sr.json()
                        for k, v in data.items():
                            if any(ck in str(k).strip().lower() for ck in CAPEX_KEYS):
                                row = v; break
                    except Exception:
                        pass
                if not row:
                    skipped += 1
                else:
                    n = 0
                    for hdr, val in row.items():
                        yr = _parse_year_from_header(hdr)
                        if yr is None:
                            continue
                        try:
                            cx = _sf(abs(float(str(val).replace(",", "").strip())))
                        except (TypeError, ValueError):
                            continue
                        if cx is None:
                            continue
                        ofh.write(json.dumps({"symbol": sym, "year": yr,
                                              "capex": cx}) + "\n")
                        n += 1
                    ofh.flush()
                    filled += n
            if dfh:
                dfh.write(sym + "\n"); dfh.flush()
            pbar.set_postfix(filled=filled, skip=skipped, err=errors)
            time.sleep(0.5 + random.random() * 0.5)
        except Exception:
            errors += 1
    ofh.close()
    if dfh:
        dfh.close()
    print(f"\n   ✅  Screener capex done — {filled:,} year-cells written, "
          f"{skipped:,} skipped, {errors:,} errors.\n", flush=True)


def build_balance_sheet_from_screener(symbols: list, meta: dict = None,
                                      out_file: str = "balancesheet.jsonl",
                                      done_file: str = "bs_done.txt"):
    """
    Scrape the Balance-Sheet line items Screener shows that we don't store cleanly:
      - equity_capital  ← BS 'Equity Capital' row (page HTML)
      - reserves        ← BS 'Reserves' row       (page HTML)
      - cwip            ← BS 'CWIP' row            (page HTML)
      - cash            ← 'Other Assets' schedule → 'Cash Equivalents' (AJAX)
    Writes results to a JSONL file (no DB lock → era-api stays UP). A separate
    loader applies them. Resilient: keep-alive Session, exponential backoff,
    done-file resume. Pass `meta` (symbol→(exchange,bse_code)) from a read-only
    connection so no write lock is taken.
    """
    import os, random, json
    sess = req.Session()
    ajx = {**_SCR_HDR, "X-Requested-With": "XMLHttpRequest"}
    CASH_KEYS = ("cash equivalents", "cash and cash equivalents",
                 "cash & equivalents", "cash & bank balances", "cash and bank")

    if meta is None:
        meta = {}
        try:
            c = get_db()
            for s, ex, bc in c.execute(
                    "SELECT symbol, exchange, bse_code FROM companies").fetchall():
                meta[s] = (ex or "NSE", bc)
            c.close()
        except Exception:
            pass

    done = set()
    if done_file and os.path.exists(done_file):
        done = set(open(done_file).read().split())
    todo = [s for s in symbols if s not in done]
    print(f"\n🏦  Screener balance-sheet schedule — {len(todo):,} to do "
          f"({len(done):,} already done)…", flush=True)

    def _get(url, headers, tries=4):
        delay = 1.0
        for _ in range(tries):
            try:
                r = sess.get(url, headers=headers, timeout=25)
                if r.status_code == 200:
                    return r
                if r.status_code in (429, 502, 503):
                    time.sleep(delay + random.random()); delay *= 2; continue
                return None
            except Exception:
                time.sleep(delay + random.random()); delay *= 2
        return None

    filled = skipped = errors = 0
    pbar = tqdm(todo, unit="co", ncols=80)
    ofh = open(out_file, "a")
    dfh = open(done_file, "a") if done_file else None
    for sym in pbar:
        try:
            ex, bc = meta.get(sym, ("NSE", None))
            slug = str(bc) if (ex == "BSE" and bc) else sym

            # Fetch page (prefer consolidated), parse BS rows + get company id
            cid = None; used_cons = True; purl = None; soup = None
            for cons in (True, False):
                purl = f"https://www.screener.in/company/{slug}/" + ("consolidated/" if cons else "")
                pr = _get(purl, _SCR_HDR)
                if pr is None:
                    continue
                m = re.search(r"/api/company/(\d+)/", pr.text)
                if m:
                    cid = m.group(1); used_cons = cons
                    soup = BeautifulSoup(pr.text, "lxml")
                    break
            if soup is None:
                skipped += 1
                if dfh: dfh.write(sym + "\n"); dfh.flush()
                time.sleep(0.4 + random.random() * 0.4)
                continue

            # Per-year accumulator
            byyear = {}
            for table in soup.find_all("table"):
                headers, row_data = _parse_table_by_rows(table)
                if _classify_table(row_data) != "bs":
                    continue
                for i, hdr in enumerate(headers):
                    yr = _parse_year_from_header(hdr)
                    if yr is None:
                        continue
                    d = byyear.setdefault(yr, {})
                    ec = _extract_value(row_data, ["equity capital", "share capital",
                                                   "equity share capital", "paid up capital"], i)
                    rs = _extract_value(row_data, ["reserves", "reserves and surplus",
                                                   "reserves & surplus"], i)
                    cw = _extract_value(row_data, ["cwip", "capital work in progress",
                                                   "capital work-in-progress", "work in progress"], i)
                    if ec is not None: d["equity_capital"] = ec
                    if rs is not None: d["reserves"] = rs
                    if cw is not None: d["cwip"] = cw

            # Cash from the 'Other Assets' schedule
            surl = (f"https://www.screener.in/api/company/{cid}/schedules/"
                    f"?parent=Other+Assets&section=balance-sheet"
                    + ("&consolidated=true" if used_cons else ""))
            sr = _get(surl, {**ajx, "Referer": purl})
            if sr is not None:
                try:
                    data = sr.json()
                    cashrow = None
                    for k, v in data.items():
                        if str(k).strip().lower() in CASH_KEYS:
                            cashrow = v; break
                    if cashrow:
                        for hdr, val in cashrow.items():
                            yr = _parse_year_from_header(hdr)
                            if yr is None:
                                continue
                            try:
                                cv = _sf(float(str(val).replace(",", "").strip()))
                            except (TypeError, ValueError):
                                continue
                            if cv is not None:
                                byyear.setdefault(yr, {})["cash"] = cv
                except Exception:
                    pass

            n = 0
            for yr, d in byyear.items():
                if not d:
                    continue
                rec = {"symbol": sym, "year": yr}
                rec.update(d)
                ofh.write(json.dumps(rec) + "\n"); n += 1
            ofh.flush()
            if n:
                filled += n
            else:
                skipped += 1
            if dfh: dfh.write(sym + "\n"); dfh.flush()
            pbar.set_postfix(filled=filled, skip=skipped, err=errors)
            time.sleep(0.5 + random.random() * 0.5)
        except Exception:
            errors += 1
    ofh.close()
    if dfh:
        dfh.close()
    print(f"\n   ✅  Screener balance-sheet done — {filled:,} year-rows written, "
          f"{skipped:,} skipped, {errors:,} errors.\n", flush=True)


def build_sectors(symbols: list):
    """
    Populate sector & industry in the companies table via yfinance.
    Uses Yahoo Finance's .info dict which includes 'sector' and 'industry'.
    Processes in batches of 50 with a short delay to avoid rate limits.
    ~15-25 min for 2,364 companies.

    Falls back to Screener.in scraping only if yfinance returns nothing.
    """
    try:
        import yfinance as yf
    except ImportError:
        import subprocess
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--quiet",
             "--break-system-packages", "yfinance"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        import yfinance as yf

    con = get_db()
    missing = [r[0] for r in con.execute(
        "SELECT symbol FROM companies WHERE sector IS NULL ORDER BY symbol"
    ).fetchall()]
    con.close()

    if not missing:
        print("   ✅  All companies already have sector data.", flush=True)
        return

    print(f"\n🏷️   Fetching sector/industry via yfinance — {len(missing):,} companies…", flush=True)
    print("   (Source: Yahoo Finance .info — ~15-25 min)\n", flush=True)

    filled = fail = 0
    BATCH = 1   # yfinance info must be fetched one ticker at a time for reliable sector data
    pbar = tqdm(missing, unit="co", ncols=80)

    for sym in pbar:
        try:
            tk   = yf.Ticker(sym + ".NS")
            info = tk.info
            sec  = info.get("sector")   or info.get("sectorKey")
            ind  = info.get("industry") or info.get("industryKey")

            # yfinance sometimes returns empty string instead of None
            sec = sec.strip() if sec and sec.strip() else None
            ind = ind.strip() if ind and ind.strip() else None

            if sec or ind:
                con = get_db()
                con.execute("""
                    UPDATE companies
                    SET sector   = COALESCE(sector,   ?),
                        industry = COALESCE(industry, ?)
                    WHERE symbol = ?
                """, [sec, ind, sym])
                con.close()
                filled += 1
            else:
                fail += 1

            pbar.set_postfix(filled=filled, fail=fail)
            time.sleep(0.3)   # polite pacing

        except Exception:
            fail += 1

    print(f"\n   ✅  Sector fill done — {filled:,} companies filled, {fail:,} not found.\n",
          flush=True)


def enrich_financials_yfinance(symbols: list):
    """
    Enrich annual financials with CapEx from yfinance cash flow statements.
    Only fills capital_expenditure where the value is still NULL in the DB
    (i.e. Screener.in investing-CF proxy was not available).
    Also back-fills shares_outstanding from yfinance info for most recent year.

    Runs in batches; uses a 1s delay to avoid yfinance rate limits.
    ~5-10 min for 2,364 companies at 0.5s/ticker.
    """
    try:
        import yfinance as yf
    except ImportError:
        import subprocess
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--quiet",
             "--break-system-packages", "yfinance"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        import yfinance as yf

    print(f"\n📡  yfinance enrichment — CapEx + shares for {len(symbols):,} symbols…", flush=True)
    print("   (Updates NULL capital_expenditure and shares_outstanding only)\n", flush=True)

    enriched = skipped = errors = 0
    pbar = tqdm(symbols, unit="co", ncols=80)

    for sym in pbar:
        try:
            tk = yf.Ticker(sym + ".NS")

            # ── CapEx from cash flow statement ─────────────────────────────
            try:
                cf = tk.cashflow  # columns = fiscal years, index = line items
                if cf is not None and not cf.empty:
                    capex_rows = [
                        idx for idx in cf.index
                        if any(k in str(idx).lower() for k in
                               ["capital expenditure", "capex", "purchase of property",
                                "acquisition of property", "purchase of fixed"])
                    ]
                    if capex_rows:
                        capex_row = cf.loc[capex_rows[0]]
                        con = get_db()
                        for col_dt, val in capex_row.items():
                            try:
                                yr = pd.to_datetime(col_dt).year
                                # yfinance fiscal year end: if month < 4 → prior FY year
                                month = pd.to_datetime(col_dt).month
                                fy_yr = yr if month >= 4 else yr - 1
                                if val is None or (hasattr(val, '__float__') and __import__('math').isnan(float(val))):
                                    continue
                                capex_val = _sf(abs(float(val)) / 1e7, nd=2)  # ₹ → ₹ Cr
                                if capex_val is not None:
                                    con.execute("""
                                        UPDATE financials
                                        SET capital_expenditure = ?
                                        WHERE symbol=? AND period='annual' AND year=?
                                          AND (capital_expenditure IS NULL
                                               OR capital_expenditure = 0)
                                    """, [capex_val, sym, fy_yr])
                                    enriched += 1
                            except Exception:
                                pass
                        con.close()
            except Exception:
                pass

            # ── Current shares outstanding from info ───────────────────────
            try:
                info = tk.info
                so = info.get("sharesOutstanding") or info.get("impliedSharesOutstanding")
                if so and float(so) > 0:
                    # Apply to the most recent annual record
                    con = get_db()
                    con.execute("""
                        UPDATE financials
                        SET shares_outstanding = ?
                        WHERE symbol=? AND period='annual'
                          AND year = (
                              SELECT MAX(year) FROM financials
                              WHERE symbol=? AND period='annual'
                          )
                          AND shares_outstanding IS NULL
                    """, [float(so), sym, sym])
                    con.close()
            except Exception:
                pass

            skipped += 1
            pbar.set_postfix(enriched=enriched, err=errors)
            time.sleep(0.5)

        except Exception:
            errors += 1

    print(f"\n   ✅  yfinance enrichment done — {enriched:,} CapEx values filled, "
          f"{errors:,} errors.\n", flush=True)


def populate_sector_benchmarks():
    """
    Compute sector-level median valuation multiples from the financials table
    and store them in sector_benchmarks. Uses the most recent 3 fiscal years.

    Metrics computed:
      pe_median          — median trailing P/E (requires price + EPS)
      ev_ebitda_median   — median EV/EBITDA (requires price + EBITDA + debt - cash + shares)
      fcf_yield_median   — median FCF yield (FCF = operatingCF - CapEx) / market cap
      roe_median         — median Return on Equity = net_profit / equity
      pat_margin_median  — median PAT margin = net_profit / revenue
    """
    con = get_db()
    today = datetime.now().strftime("%Y-%m-%d")

    print("\n🏭  Computing sector benchmarks…", flush=True)

    # Only compute ratios we can derive from stored data (no live price needed)
    # ROE and PAT margin can be computed from financials alone.
    # P/E and EV/EBITDA require current price — skip for now, add after price join.
    sql_roe = """
        INSERT OR REPLACE INTO sector_benchmarks (sector, metric, value, updated_date)
        SELECT
            c.sector,
            'roe_median'  AS metric,
            -- equity: use actual equity field; fallback to (assets - debt) proxy
            MEDIAN(
                f.net_profit / NULLIF(
                    COALESCE(
                        NULLIF(f.equity, 0),
                        NULLIF(f.assets - COALESCE(f.debt, 0), 0)
                    ), 0
                )
            ) AS value,
            CAST(? AS DATE)
        FROM financials f
        JOIN companies c ON c.symbol = f.symbol
        WHERE f.period = 'annual'
          AND f.year >= (SELECT MAX(year) - 2 FROM financials WHERE period='annual')
          AND f.net_profit IS NOT NULL
          AND (f.equity IS NOT NULL OR f.assets IS NOT NULL)
          AND c.sector IS NOT NULL
        GROUP BY c.sector
        HAVING COUNT(*) >= 5
    """

    sql_pat = """
        INSERT OR REPLACE INTO sector_benchmarks (sector, metric, value, updated_date)
        SELECT
            c.sector,
            'pat_margin_median' AS metric,
            MEDIAN(f.net_profit / NULLIF(f.revenue, 0)) AS value,
            CAST(? AS DATE)
        FROM financials f
        JOIN companies c ON c.symbol = f.symbol
        WHERE f.period = 'annual'
          AND f.year >= (SELECT MAX(year) - 2 FROM financials WHERE period='annual')
          AND f.net_profit IS NOT NULL
          AND f.revenue IS NOT NULL AND f.revenue != 0
          AND c.sector IS NOT NULL
        GROUP BY c.sector
        HAVING COUNT(*) >= 5
    """

    sql_fcf = """
        INSERT OR REPLACE INTO sector_benchmarks (sector, metric, value, updated_date)
        SELECT
            c.sector,
            'fcf_to_pat_median' AS metric,
            MEDIAN(
                (f.operating_cash_flow - COALESCE(f.capital_expenditure, 0))
                / NULLIF(f.net_profit, 0)
            ) AS value,
            CAST(? AS DATE)
        FROM financials f
        JOIN companies c ON c.symbol = f.symbol
        WHERE f.period = 'annual'
          AND f.year >= (SELECT MAX(year) - 2 FROM financials WHERE period='annual')
          AND f.operating_cash_flow IS NOT NULL
          AND f.net_profit IS NOT NULL AND f.net_profit != 0
          AND c.sector IS NOT NULL
        GROUP BY c.sector
        HAVING COUNT(*) >= 5
    """

    sql_dep = """
        INSERT OR REPLACE INTO sector_benchmarks (sector, metric, value, updated_date)
        SELECT
            c.sector,
            'da_to_revenue_median' AS metric,
            MEDIAN(f.depreciation_amortisation / NULLIF(f.revenue, 0)) AS value,
            CAST(? AS DATE)
        FROM financials f
        JOIN companies c ON c.symbol = f.symbol
        WHERE f.period = 'annual'
          AND f.year >= (SELECT MAX(year) - 2 FROM financials WHERE period='annual')
          AND f.depreciation_amortisation IS NOT NULL
          AND f.revenue IS NOT NULL AND f.revenue != 0
          AND c.sector IS NOT NULL
        GROUP BY c.sector
        HAVING COUNT(*) >= 5
    """

    sql_tax = """
        INSERT OR REPLACE INTO sector_benchmarks (sector, metric, value, updated_date)
        SELECT
            c.sector,
            'eff_tax_rate_median' AS metric,
            MEDIAN(f.tax_expense / NULLIF(f.profit_before_tax, 0)) AS value,
            CAST(? AS DATE)
        FROM financials f
        JOIN companies c ON c.symbol = f.symbol
        WHERE f.period = 'annual'
          AND f.year >= (SELECT MAX(year) - 2 FROM financials WHERE period='annual')
          AND f.tax_expense IS NOT NULL
          AND f.profit_before_tax IS NOT NULL AND f.profit_before_tax > 0
          AND c.sector IS NOT NULL
        GROUP BY c.sector
        HAVING COUNT(*) >= 5
    """

    for name, sql in [
        ("ROE",            sql_roe),
        ("PAT Margin",     sql_pat),
        ("FCF/PAT",        sql_fcf),
        ("D&A/Revenue",    sql_dep),
        ("Eff. Tax Rate",  sql_tax),
    ]:
        try:
            con.execute(sql, [today])
            n = con.execute("SELECT COUNT(*) FROM sector_benchmarks").fetchone()[0]
            print(f"   {name}: done ({n} sector rows total)", flush=True)
        except Exception as e:
            print(f"   {name}: ⚠️  {e}", flush=True)

    con.close()
    print("   ✅  Sector benchmarks updated.\n", flush=True)


# ══════════════════════════════════════════════════════════════════════════════
#  TABLE 4 — CORPORATE ACTIONS  (NSE archives)
# ══════════════════════════════════════════════════════════════════════════════
def _normalise_date(raw: str) -> str | None:
    """
    Convert any date string NSE might return to YYYY-MM-DD.
    Handles: '22-Apr-2024', '22-APR-2024', '2024-04-22', '22/04/2024', etc.
    Returns None if unparseable.
    """
    raw = str(raw).strip()
    if not raw or raw.lower() in ("nan","none",""):
        return None
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d", "%d/%m/%Y",
                "%d-%b-%y", "%Y/%m/%d", "%b %d, %Y"):
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    # Last resort: let pandas try
    try:
        return pd.to_datetime(raw, dayfirst=True).strftime("%Y-%m-%d")
    except Exception:
        return None


def _fetch_nse_corporate_actions() -> list:
    """
    Download corporate actions from NSE's public archives.
    Tries NSE JSON API first, then falls back to public CSV archives.
    Dates are normalised to YYYY-MM-DD before returning.
    """
    all_rows = []

    # NSE provides corporate actions via their public announcements archive
    csv_urls = [
        "https://archives.nseindia.com/content/equities/CA_FORTHCOMING.csv",
        "https://archives.nseindia.com/content/equities/DEMERGER.csv",
    ]

    ca_url = "https://www.nseindia.com/api/corporates-corporateActions?index=equities"

    # Try NSE API with proper session handling
    session = req.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Referer": "https://www.nseindia.com/companies-listing/corporate-actions",
        "X-Requested-With": "XMLHttpRequest",
    })

    try:
        session.get("https://www.nseindia.com", timeout=15)
        time.sleep(1)
        session.get("https://www.nseindia.com/companies-listing/corporate-actions", timeout=15)
        time.sleep(1)
        r = session.get(ca_url, timeout=20)
        if r.ok:
            data = r.json()
            if isinstance(data, list) and data:
                for item in data:
                    try:
                        sym     = str(item.get("symbol","")).strip().upper()
                        raw_dt  = str(item.get("exDate","") or item.get("exdate","")).strip()
                        date    = _normalise_date(raw_dt)
                        remarks = str(item.get("subject","") or item.get("purpose","")).strip()
                        atype_raw = remarks.lower()
                        val     = None

                        if "div" in atype_raw:
                            atype = "dividend"
                            m = re.search(r"rs\.?\s*([\d.]+)", atype_raw)
                            if m:
                                val = float(m.group(1))
                        elif "split" in atype_raw:
                            atype = "split"
                        elif "bonus" in atype_raw:
                            atype = "bonus"
                        elif "rights" in atype_raw:
                            atype = "rights"
                        elif "buyback" in atype_raw:
                            atype = "buyback"
                        else:
                            atype = "other"

                        if sym and date:
                            all_rows.append((sym, date, atype, val,
                                             remarks[:200] if remarks else None))
                    except Exception:
                        pass
    except Exception as e:
        print(f"   ℹ️   NSE CA API not available ({e}), using CSV fallback…", flush=True)

    # CSV fallback from public archive
    for url in csv_urls:
        try:
            r = req.get(url, headers=_BHAV_HDR, timeout=20)
            if not r.ok:
                continue
            df = pd.read_csv(io.StringIO(r.text))
            df.columns = [c.strip().upper() for c in df.columns]
            for _, row in df.iterrows():
                try:
                    sym    = str(row.get("SYMBOL","")).strip().upper()
                    raw_dt = str(row.get("EX-DATE","") or row.get("DATE","")).strip()
                    date   = _normalise_date(raw_dt)
                    if sym and date:
                        purpose = str(row.get("PURPOSE","")).strip()
                        all_rows.append((sym, date, "corporate_action", None,
                                         purpose[:200] if purpose else None))
                except Exception:
                    pass
        except Exception:
            continue

    return all_rows


def build_corporate_actions():
    print("\n📋  Downloading corporate actions from NSE…", flush=True)
    rows = _fetch_nse_corporate_actions()
    if not rows:
        print("   ℹ️   No corporate action data available right now.", flush=True)
        return

    con = get_db()
    con.executemany("""
        INSERT OR REPLACE INTO corporate_actions (symbol, date, action_type, value, remarks)
        VALUES (?,?,?,?,?)
    """, rows)
    con.close()
    print(f"   ✅  {len(rows):,} corporate action records saved.\n", flush=True)


# ── Splits & bonuses (two layers) ────────────────────────────────────────────
# Layer 1: yfinance .splits — historical, exchange-aware, covers stock SPLITS and
#   BONUS issues (Yahoo folds a bonus into a split-equivalent ratio). Stored as
#   action_type='split'. This is the back-fill + the workhorse for the DQ
#   price-outlier suppression (a big unadjusted drop that coincides with a
#   recorded split/bonus is expected, not a bad tick).
# Layer 2: exchange corp-action feeds (NSE + BSE) — proper 'bonus' vs 'split'
#   LABELS for forthcoming/recent actions (yfinance can't distinguish them, and
#   misses some). Together: historical coverage (L1) + accurate labels (L2).

def build_splits_from_yfinance(symbols: list[str] | None = None, delay: float = 0.2):
    import yfinance as yf
    con = get_db()
    meta = {s: ((ex or "NSE"), bc) for s, ex, bc in
            con.execute("SELECT symbol, exchange, bse_code FROM companies").fetchall()}
    syms = symbols or list(meta)

    def _yahoo(sym):
        ex, bc = meta.get(sym, ("NSE", None))
        if ex == "BSE":
            return f"{bc}.BO" if bc else f"{sym}.BO"
        return f"{sym}.NS"

    print(f"\n🔀  yfinance splits/bonuses for {len(syms):,} symbols (historical)…", flush=True)
    total = 0
    for i, sym in enumerate(syms, 1):
        try:
            sp = yf.Ticker(_yahoo(sym)).splits
        except Exception:
            time.sleep(delay); continue
        # yfinance returns None (not an empty Series) for some tickers — e.g.
        # rights-entitlement symbols like SHAH-RE1 ("Period 'max' is invalid").
        # Guard so one bad ticker can't crash the whole back-fill.
        if sp is None or len(sp) == 0:
            time.sleep(delay); continue
        for dt, ratio in sp.items():
            try:
                r = float(ratio)
            except Exception:
                continue
            if not r or abs(r - 1.0) < 1e-9:
                continue
            d = dt.date().isoformat() if hasattr(dt, "date") else str(dt)[:10]
            con.execute(
                "INSERT OR REPLACE INTO corporate_actions (symbol,date,action_type,value,remarks) "
                "VALUES (?,?,?,?,?)", [sym, d, "split", r, "yfinance split/bonus ratio"])
            total += 1
        time.sleep(delay)
        if i % 250 == 0:
            print(f"   [{i}/{len(syms)}] {total} split/bonus rows so far", flush=True)
    con.close()
    print(f"   ✅  yfinance: {total} split/bonus rows.", flush=True)


def _fetch_bse_bonus_splits() -> list:
    """Layer 2 (BSE): parse the BSE corp-actions feed for bonus/split, returning
    (symbol, date, action_type, value, remarks). BSE symbol = scrip_id (matches
    our companies.symbol for BSE names)."""
    H = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.bseindia.com/",
         "Origin": "https://www.bseindia.com"}
    out = []
    try:
        con = get_db()
        bse_syms = {s for (s,) in con.execute(
            "SELECT symbol FROM companies WHERE exchange='BSE'").fetchall()}
        con.close()
        data = req.get("https://api.bseindia.com/BseIndiaAPI/api/Corpaction/w?scripcode=",
                       headers=H, timeout=30).json()
    except Exception as e:
        print(f"   ⚠️  BSE corp-actions fetch failed: {e}", flush=True)
        return out
    for row in data if isinstance(data, list) else []:
        purpose = (row.get("Purpose") or "")
        pl = purpose.lower()
        sec = (row.get("Security") or "").strip().upper()
        d = _normalise_date(row.get("ExDate") or "")
        if not d or sec not in bse_syms:
            continue
        if "bonus" in pl:
            at = "bonus"
        elif "split" in pl or "sub-division" in pl or "subdivision" in pl or "face value" in pl:
            at = "split"
        else:
            continue
        out.append((sec, d, at, None, f"BSE: {purpose.strip()}"))
    return out


def build_corp_splits_bonuses(symbols: list[str] | None = None):
    """Both layers: yfinance historical splits/bonuses + exchange feeds (NSE+BSE)
    for proper bonus/split labels."""
    build_splits_from_yfinance(symbols)
    print("\n🏷️   Exchange bonus/split labels (NSE + BSE feeds)…", flush=True)
    rows = []
    try:
        rows += [r for r in _fetch_nse_corporate_actions() if len(r) >= 3 and r[2] in ("split", "bonus")]
    except Exception as e:
        print(f"   ⚠️  NSE feed: {e}", flush=True)
    try:
        rows += _fetch_bse_bonus_splits()
    except Exception as e:
        print(f"   ⚠️  BSE feed: {e}", flush=True)
    if rows:
        con = get_db()
        con.executemany(
            "INSERT OR REPLACE INTO corporate_actions (symbol,date,action_type,value,remarks) "
            "VALUES (?,?,?,?,?)", rows)
        con.close()
    print(f"   ✅  exchange labels: {len(rows)} bonus/split rows.", flush=True)


def _fetch_merger_announcements(symbols: list[str]) -> list:
    """
    Fetch merger/amalgamation announcements from NSE corporate announcements API.
    Calls per-symbol: /api/corporate-announcements?index=equities&symbol=X
    Filters for desc containing 'amalgamation' or 'merger'.
    Date format in response: DDMMYYYYHHMMSS (e.g. '01072023073519').
    """
    rows = []

    session = req.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.nseindia.com/",
    })

    # Initialise session cookies (NSE bot-protection requires this)
    try:
        session.get("https://www.nseindia.com", timeout=15)
        time.sleep(1.5)
        session.get("https://www.nseindia.com/companies-listing/corporate-announcements", timeout=15)
        time.sleep(1.5)
    except Exception as e:
        print(f"   ⚠️  NSE session init failed: {e}", flush=True)
        return rows

    total = len(symbols)
    saved = 0
    skipped = 0

    for i, symbol in enumerate(symbols, 1):
        url = (
            f"https://www.nseindia.com/api/corporate-announcements"
            f"?index=equities&symbol={symbol}"
        )
        try:
            r = session.get(url, timeout=15)
            if not r.ok:
                skipped += 1
                time.sleep(SCRAPE_DELAY)
                continue

            data = r.json()
            if not isinstance(data, list):
                skipped += 1
                time.sleep(SCRAPE_DELAY)
                continue

            for item in data:
                desc = str(item.get("desc", "") or "").strip().lower()
                if "amalgamation" not in desc and "merger" not in desc:
                    continue

                # Date format: DDMMYYYYHHMMSS
                raw_dt = str(item.get("dt", "")).strip()
                date = None
                if len(raw_dt) >= 8:
                    try:
                        date = f"{raw_dt[4:8]}-{raw_dt[2:4]}-{raw_dt[0:2]}"  # → YYYY-MM-DD
                    except Exception:
                        pass

                if not date:
                    # Fall back to an_dt: "01-Jul-2023 07:35:19"
                    date = _normalise_date(str(item.get("an_dt", "")).split(" ")[0])

                remarks = str(item.get("attchmntText", "") or item.get("desc", "")).strip()
                if date:
                    rows.append((symbol, date, "merger", None, remarks[:200] if remarks else None))
                    saved += 1

            if i % 50 == 0:
                print(f"   [{i}/{total}] {saved} merger records found so far…", flush=True)

            time.sleep(SCRAPE_DELAY)

        except Exception as e:
            print(f"   ⚠️  {symbol}: {e}", flush=True)
            skipped += 1
            time.sleep(SCRAPE_DELAY)
            continue

    print(f"   Processed {total} symbols — {saved} merger records, {skipped} skipped.", flush=True)
    return rows


def build_merger_announcements():
    print("\n🔀  Fetching merger/amalgamation announcements from NSE…", flush=True)
    print("   This calls the announcements API per symbol (~47 min for all stocks).", flush=True)

    symbols = load_companies()
    print(f"   {len(symbols)} companies to check.\n", flush=True)

    rows = _fetch_merger_announcements(symbols)

    if not rows:
        print("   ℹ️   No merger announcements found.", flush=True)
        return

    con = get_db()
    con.executemany("""
        INSERT OR REPLACE INTO corporate_actions (symbol, date, action_type, value, remarks)
        VALUES (?,?,?,?,?)
    """, rows)
    con.close()
    print(f"   ✅  {len(rows):,} merger records saved to corporate_actions.\n", flush=True)


# ══════════════════════════════════════════════════════════════════════════════
#  TABLE 5 — SHAREHOLDING  (Screener.in)
# ══════════════════════════════════════════════════════════════════════════════
def _scrape_shareholding(symbol: str) -> list:
    """Scrape quarterly shareholding pattern from Screener.in using section id='shareholding'."""
    records = []
    slugs   = [symbol, symbol.replace("&", "AND")]

    for slug in slugs:
        for url in (
            f"https://www.screener.in/company/{slug}/consolidated/",
            f"https://www.screener.in/company/{slug}/",
        ):
            try:
                r = req.get(url, headers=_SCR_HDR, timeout=20)
                if not r.ok:
                    continue
                soup    = BeautifulSoup(r.text, "lxml")
                section = soup.find("section", id="shareholding")
                if not section:
                    continue

                table = section.find("table")
                if not table:
                    continue

                headers, row_data = _parse_table_by_rows(table)

                for i, hdr in enumerate(headers):
                    try:
                        dt_q        = pd.to_datetime(hdr, format="%b %Y")
                        quarter_end = dt_q.strftime("%Y-%m-%d")
                    except Exception:
                        continue

                    record = (
                        symbol,
                        quarter_end,
                        _extract_value(row_data, ["promoter"], i),
                        _extract_value(row_data, ["fii","foreign inst"], i),
                        _extract_value(row_data, ["dii","domestic inst"], i),
                        _extract_value(row_data, ["public"], i),
                        None,  # total_shares
                    )
                    records.append(record)

                if records:
                    return records

            except Exception:
                continue

    return records


def build_shareholding(symbols: list):
    """Scrape shareholding patterns for all symbols."""
    con = get_db()
    done_syms = {r[0] for r in con.execute("SELECT DISTINCT symbol FROM shareholding").fetchall()}
    con.close()

    todo = [s for s in symbols if s not in done_syms]
    if not todo:
        print("   ✅  Shareholding already loaded for all companies.", flush=True)
        return

    print(f"\n🏦  Scraping shareholding — {len(todo):,} companies…", flush=True)

    success = fail = rows = 0
    pbar = tqdm(todo, unit="co", ncols=80)
    for sym in pbar:
        try:
            records = _scrape_shareholding(sym)
            if records:
                con = get_db()
                con.executemany("""
                    INSERT OR REPLACE INTO shareholding
                    (symbol, quarter_end, promoter_pct, fii_pct, dii_pct, public_pct, total_shares)
                    VALUES (?,?,?,?,?,?,?)
                """, records)
                con.close()
                success += 1
                rows += len(records)
                _record_company(sym, "ok", rows=len(records))
                _record_provenance(sym, "shareholding", "latest", "screener", "screener.in", "ok", len(records))
            else:
                fail += 1
                _record_company(sym, "none")
                _record_provenance(sym, "shareholding", "latest", "screener", "screener.in", "empty", 0)
            pbar.set_postfix(ok=success, fail=fail)
        except Exception as e:  # noqa: BLE001
            fail += 1
            _record_company(sym, "failed", error=str(e))
            _record_provenance(sym, "shareholding", "latest", "screener", "screener.in", "failed", 0)
        time.sleep(SCRAPE_DELAY)

    print(f"\n   ✅  Shareholding done — {success:,} companies.\n", flush=True)
    # Per-run stats for the Data-Ops detail view (rows_affected = shareholding rows
    # upserted this run; was previously blank → run showed "—").
    _RESULT.update({"companies_ok": success, "companies_none": fail,
                    "rows_affected": rows, "rows_fetched": rows,
                    "symbols_requested": len(symbols), "symbols_scraped": len(todo)})


# ══════════════════════════════════════════════════════════════════════════════
#  UTILITIES
# ══════════════════════════════════════════════════════════════════════════════
def _sf(v, nd: int = 2):
    """Safe float — returns None for NaN/inf/bad values."""
    try:
        f = float(str(v).replace(",","").strip())
        import math
        return None if math.isnan(f) or math.isinf(f) else round(f, nd)
    except Exception:
        return None


def query_example(symbol: str = "TCS"):
    """Run a few example queries to verify the DB is working."""
    con = get_db()
    print(f"\n🔍  Example queries for {symbol}:")
    print("─" * 50)

    rows = con.execute("""
        SELECT date, close, volume FROM prices
        WHERE symbol=? ORDER BY date DESC LIMIT 5
    """, [symbol]).fetchall()
    print(f"\n  Last 5 price rows:")
    for r in rows:
        print(f"    {r[0]}  ₹{r[1]:>8.2f}  vol={r[2]:,}" if r[2] else f"    {r[0]}  ₹{r[1]:>8.2f}")

    rows = con.execute("""
        SELECT year, revenue, net_profit, eps FROM financials
        WHERE symbol=? AND period='annual' ORDER BY year DESC LIMIT 5
    """, [symbol]).fetchall()
    if rows:
        print(f"\n  Annual financials (₹ Cr):")
        for r in rows:
            print(f"    FY{r[0]}  Rev={r[1]:>10.0f}  PAT={r[2]:>8.0f}  EPS={r[3]}" if r[1] else f"    FY{r[0]}  no data")

    rows = con.execute("""
        SELECT quarter_end, promoter_pct, fii_pct, dii_pct, public_pct
        FROM shareholding WHERE symbol=? ORDER BY quarter_end DESC LIMIT 4
    """, [symbol]).fetchall()
    if rows:
        print(f"\n  Shareholding (%):")
        for r in rows:
            print(f"    {r[0]}  Promoter={r[1]}  FII={r[2]}  DII={r[3]}  Public={r[4]}")

    rows = con.execute("""
        SELECT date, action_type, value, remarks FROM corporate_actions
        WHERE symbol=? ORDER BY date DESC LIMIT 5
    """, [symbol]).fetchall()
    if rows:
        print(f"\n  Corporate actions:")
        for r in rows:
            print(f"    {r[0]}  {r[1]}  val={r[2]}  {str(r[3])[:60]}")

    print()
    con.close()


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════════════════
def main():
    parser = argparse.ArgumentParser(description="India Market Database Builder")
    parser.add_argument("--update",      action="store_true", help="Daily update (prices only)")
    parser.add_argument("--status",      action="store_true", help="Print DB stats")
    parser.add_argument("--companies",   action="store_true", help="Refresh the NSE company list only (load_companies); BSE via load_bse_companies.py")
    parser.add_argument("--financials",  action="store_true", help="Refresh financials only")
    parser.add_argument("--shareholding",action="store_true", help="Refresh shareholding only")
    parser.add_argument("--actions",     action="store_true", help="Refresh corporate actions only")
    parser.add_argument("--splits",      action="store_true", help="Ingest splits+bonuses: yfinance historical (Layer 1) + NSE/BSE bonus/split labels (Layer 2)")
    parser.add_argument("--refresh-chunk", action="store_true",
                        help="Throttled, resumable bulk financials refresh — re-scrape one "
                             "chunk of companies below the latest FY (most-behind first), "
                             "IP-safe. Schedule nightly to converge the whole universe.")
    parser.add_argument("--chunk-size",  type=int,   default=400, help="Companies per --refresh-chunk run (default 400)")
    parser.add_argument("--chunk-delay", type=float, default=2.5, help="Per-request delay (s) for --refresh-chunk; +jitter (default 2.5)")
    parser.add_argument("--chunk-cutoff",type=int,   default=None, help="Refresh companies whose latest annual year < this (default: current FY)")
    parser.add_argument("--chunk-max-age", type=int, default=10, help="Don't re-attempt a company seen within this many days (default 10)")
    parser.add_argument("--mergers",     action="store_true", help="Fetch merger/amalgamation announcements from NSE per-symbol (~47 min)")
    parser.add_argument("--prices",      action="store_true", help="(Re)build price history only")
    parser.add_argument("--reprice",     action="store_true", help="Clear empty fetched_dates and retry missing price dates")
    parser.add_argument("--fill-gap",    action="store_true", help="Fill recent price gap (Jul 2024→now) via yfinance batch")
    parser.add_argument("--gap-from",   default="2024-07-06", help="Start date for gap fill (default: 2024-07-06)")
    parser.add_argument("--enrich",      action="store_true",
                        help="Valuation enrichment: migrate schema, re-scrape all financials "
                             "for new DCF/EV fields, fill CapEx via yfinance, build sector benchmarks. "
                             "~2-4 hrs total.")
    parser.add_argument("--benchmarks",  action="store_true",
                        help="Recompute sector_benchmarks from existing financials data (fast).")
    parser.add_argument("--sector",      action="store_true",
                        help="Scrape sector/industry from Screener.in for companies with NULL sector. "
                             "~45 min. Run before --benchmarks if sector data is missing.")
    parser.add_argument("--fix-cash",    action="store_true",
                        help="Fill NULL cash_equivalents from yfinance balance sheet. ~25 min. "
                             "Safe to re-run — only updates NULL rows.")
    parser.add_argument("--enrich-gaps", action="store_true",
                        help="Targeted gap-fill: re-scrape Screener.in only for companies whose "
                             "latest annual year is missing operating_cash_flow, cash_equivalents, "
                             "depreciation_amortisation, or profit_before_tax. Then runs yfinance "
                             "cash fallback for still-null rows. ~60 min. Safe to re-run.")
    parser.add_argument("--test",        nargs="*",           help="Test specific tickers")
    parser.add_argument("--years",       type=int, default=PRICE_YEARS, help=f"Years of history (default {PRICE_YEARS})")
    # ── Conditional-trigger flags (Data-Ops console) ──
    parser.add_argument("--symbols-file", default=None,
                        help="Operate only on the newline-delimited symbols in this file "
                             "(instead of the whole universe).")
    parser.add_argument("--date-from",   default=None, help="Start date (alias for --gap-from on price jobs)")
    parser.add_argument("--date-to",     default=None, help="End date (upper bound for price gap fill)")
    parser.add_argument("--merge-mode",  choices=["overwrite", "append", "coalesce"], default=None,
                        help="financials upsert mode (default coalesce: never blanks good data)")
    parser.add_argument("--result-json", default=None, help="Write {rows_*} job stats to this path on exit")
    parser.add_argument("--run-id", default=None, help="Data-Ops run id — links batch change-log entries")
    args = parser.parse_args()

    # Wire the conditional-trigger globals before any job runs.
    global _MERGE_MODE, _SYMBOLS_FILE_LIST, _RESULT_JSON_PATH, _RUN_ID
    _MERGE_MODE = getattr(args, "merge_mode", None) or "coalesce"
    _RESULT_JSON_PATH = getattr(args, "result_json", None)
    if _RESULT_JSON_PATH:
        _atexit.register(_write_result)
    _RUN_ID = getattr(args, "run_id", None)
    if _RUN_ID:
        _atexit.register(_flush_changelog)
        _atexit.register(_flush_provenance)   # DH1: persist per-datum fetch attempts
    _sf = getattr(args, "symbols_file", None)
    if _sf:
        try:
            with open(_sf) as _fh:
                _SYMBOLS_FILE_LIST = [ln.strip().upper() for ln in _fh if ln.strip()]
            print(f"🎯  Restricted to {len(_SYMBOLS_FILE_LIST)} symbols from {_sf}", flush=True)
        except Exception as _e:
            print(f"⚠️  could not read --symbols-file {_sf}: {_e}", flush=True)

    print("🇮🇳  India Market Database")
    print("=" * 45)
    print(f"   DB: {DB_PATH}\n")

    init_db()

    if args.status:
        print_stats()
        return

    if getattr(args, "companies", False):
        print("🏢  Refreshing NSE company list…\n")
        load_companies()
        print_stats()
        return

    if args.test is not None:
        tickers = args.test if args.test else ["TCS", "RELIANCE", "INFY"]
        for t in tickers:
            query_example(t)
        return

    if args.update:
        print("📅  Daily update mode\n")
        update_prices_today()
        print_stats()
        return

    if args.reprice:
        print("🔄  Clearing empty fetched_dates and re-downloading missing prices…\n")
        n = clear_empty_fetched_dates()
        if n:
            build_price_history(years=args.years)
        print_stats()
        return

    if getattr(args, "fill_gap", False):
        _from = getattr(args, "date_from", None) or getattr(args, "gap_from", "2024-07-06")
        fill_recent_gap(from_date=_from, to_date=getattr(args, "date_to", None))
        print_stats()
        return

    if args.benchmarks:
        populate_sector_benchmarks()
        print_stats()
        return

    if getattr(args, "splits", False):
        # Both layers: yfinance historical splits/bonuses + NSE/BSE bonus/split labels.
        build_corp_splits_bonuses(_resolve_universe())
        print_stats()
        return

    if getattr(args, "refresh_chunk", False):
        if _SYMBOLS_FILE_LIST is not None:
            # explicit subset → re-scrape exactly those (chunk self-selection bypassed)
            build_financials(_resolve_universe(), force=True, delay=args.chunk_delay)
            populate_sector_benchmarks()
        else:
            refresh_financials_chunked(
                chunk_size=args.chunk_size, delay=args.chunk_delay,
                cutoff_year=args.chunk_cutoff, max_age_days=args.chunk_max_age)
        print_stats()
        return

    if args.sector:
        symbols = load_companies()
        build_sectors(symbols)
        populate_sector_benchmarks()
        print_stats()
        return

    if getattr(args, "fix_cash", False):
        symbols = _resolve_universe()
        build_cash_from_yfinance(symbols)
        populate_sector_benchmarks()   # recompute now that cash is available
        print_stats()
        return

    if getattr(args, "enrich_gaps", False):
        print("🔍  Enrich-gaps mode — targeted re-scrape for missing valuation fields\n", flush=True)
        con = get_db()
        # Find the latest annual year for each company, then filter to those
        # missing any of the key valuation fields in that year.
        gap_rows = con.execute("""
            WITH latest AS (
                SELECT symbol, MAX(year) AS yr
                FROM   financials
                WHERE  period = 'annual' AND quarter = 0
                GROUP  BY symbol
            )
            SELECT f.symbol
            FROM   financials f
            JOIN   latest l ON l.symbol = f.symbol AND l.yr = f.year
            WHERE  f.period  = 'annual'
              AND  f.quarter = 0
              AND  (
                    f.operating_cash_flow       IS NULL
                 OR f.cash_equivalents          IS NULL
                 OR f.depreciation_amortisation IS NULL
                 OR f.profit_before_tax         IS NULL
              )
            ORDER  BY f.symbol
        """).fetchall()
        con.close()

        gap_syms = [r[0] for r in gap_rows]
        print(f"   Found {len(gap_syms):,} companies with gaps in latest-year valuation fields.", flush=True)

        if gap_syms:
            print(f"\n   Step 1/3 — Re-scraping {len(gap_syms):,} companies from Screener.in…", flush=True)
            print(f"   (Estimated time: {len(gap_syms) * SCRAPE_DELAY / 3600:.1f}–"
                  f"{len(gap_syms) * SCRAPE_DELAY * 2 / 3600:.1f} hrs)\n", flush=True)
            build_financials(gap_syms, force=True)

            print("\n   Step 2/3 — yfinance cash fallback for still-null rows…", flush=True)
            build_cash_from_yfinance(gap_syms)

            print("\n   Step 3/3 — Recomputing sector benchmarks…", flush=True)
            populate_sector_benchmarks()
        else:
            print("   ✅  No gaps found — all companies have complete latest-year valuation data!", flush=True)

        print_stats()
        return

    if args.enrich:
        print("🔬  Valuation enrichment mode\n")
        print("   Step 1/4 — Schema migration…", flush=True)
        migrate_financials_schema()
        symbols = load_companies()
        print("   Step 2/4 — Re-scraping all financials (new valuation fields)…", flush=True)
        build_financials(symbols, force=True)
        print("   Step 3/4 — yfinance CapEx enrichment…", flush=True)
        enrich_financials_yfinance(symbols)
        print("   Step 4/4 — Sector benchmarks…", flush=True)
        populate_sector_benchmarks()
        print_stats()
        print("✅  Valuation enrichment complete!\n"
              "   DB now has: operating_cash_flow, capital_expenditure, depreciation_amortisation,\n"
              "               shares_outstanding, cash_equivalents, profit_before_tax, tax_expense\n"
              "   Sector benchmarks: ROE, PAT margin, FCF/PAT, D&A/Revenue, Eff. tax rate\n")
        return

    # Full build or targeted refresh
    symbols = _resolve_universe()

    if args.prices or not (args.financials or args.shareholding or args.actions):
        build_price_history(years=args.years)

    if args.actions or not (args.prices or args.financials or args.shareholding or args.mergers):
        build_corporate_actions()

    if args.mergers:
        build_merger_announcements()
        print_stats()
        return

    if args.financials or not (args.prices or args.shareholding or args.actions):
        build_financials(symbols)

    if args.shareholding or not (args.prices or args.financials or args.actions):
        build_shareholding(symbols)

    print_stats()
    print("✅  All done! Run with --test TCS RELIANCE to verify data.\n")


if __name__ == "__main__":
    main()
