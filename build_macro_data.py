#!/usr/bin/env python3
"""
build_macro_data.py
===================
Builds and refreshes the macro_data table in india_market.duckdb.

Fetches the following series (as far back as data allows):
  MARKET PRICES (daily, via yfinance)
    usd_inr              — USD/INR exchange rate
    brent_crude_usd      — Brent crude oil ($/bbl)
    wti_crude_usd        — WTI crude oil ($/bbl)
    gold_usd             — Gold spot price ($/oz)
    gold_inr             — Gold in INR (gold_usd × usd_inr)
    nifty50              — NIFTY 50 index close
    bse_sensex           — BSE SENSEX index close

  ECONOMIC INDICATORS (monthly/quarterly/annual, via World Bank + FRED)
    india_cpi_yoy        — India CPI inflation YoY % (World Bank)
    india_wpi_yoy        — India WPI inflation YoY % (World Bank proxy)
    india_gdp_usd_bn     — India nominal GDP (USD billions, annual, World Bank)
    india_gdp_growth_pct — India real GDP growth % (World Bank)
    us_gdp_usd_bn        — US nominal GDP (USD billions, quarterly, World Bank)
    us_gdp_growth_pct    — US real GDP growth % (World Bank)
    us_unemployment_pct  — US unemployment rate % (World Bank / FRED)
    us_cpi_yoy           — US CPI inflation YoY % (World Bank)
    us_fed_rate_pct      — US Federal Funds Rate % (World Bank / FRED)
    india_repo_rate_pct  — RBI repo rate % (hardcoded history + yfinance proxy)

Usage:
    python3 build_macro_data.py              # full build / refresh all
    python3 build_macro_data.py --prices-only # only daily market prices
    python3 build_macro_data.py --econ-only   # only economic indicators
    python3 build_macro_data.py --status      # show table stats only

Stop stock_server.py before running (holds DB write lock).
"""

import sys, os, time, argparse
from datetime import datetime, date, timedelta
from pathlib import Path

# ── Bootstrap ──────────────────────────────────────────────────────────────────
def _pip(*pkgs):
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install",
                           "--break-system-packages", "-q", *pkgs])

for pkg, imp in [("duckdb","duckdb"), ("yfinance","yfinance"),
                 ("pandas","pandas"), ("requests","requests")]:
    try:
        __import__(imp)
    except ImportError:
        print(f"  Installing {pkg}…")
        _pip(pkg)

import duckdb, yfinance as yf, pandas as pd, requests

# ── Paths ──────────────────────────────────────────────────────────────────────
_THIS    = Path(__file__).resolve().parent
ERA_ROOT = _THIS.parent

# ── Load .env from ERA/ root (picks up FRED_API_KEY, ANTHROPIC_API_KEY, etc.) ─
def _load_dotenv():
    env_path = ERA_ROOT / ".env"
    if not env_path.exists():
        return
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val

_load_dotenv()

# ── DB path ────────────────────────────────────────────────────────────────────
DB_SEARCH = [
    ERA_ROOT / "india_market.duckdb",
    Path.home() / "Desktop" / "ERA" / "india_market.duckdb",
]

def find_db() -> Path:
    # Honor LOCAL_DB_PATH (the copy-swap scratch the Data-Ops worker points us at),
    # so this writes the scratch copy — not the live file the API is reading. This
    # is what lets the macro refresh run with the site up (no downtime).
    env_db = os.environ.get("LOCAL_DB_PATH", "").strip()
    if env_db:
        return Path(env_db)
    for p in DB_SEARCH:
        if p.exists():
            return p
    raise FileNotFoundError("india_market.duckdb not found")

# ── Schema ─────────────────────────────────────────────────────────────────────
CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS macro_data (
    date      DATE    NOT NULL,
    metric    VARCHAR NOT NULL,
    value     DOUBLE,
    unit      VARCHAR,
    frequency VARCHAR,   -- 'daily' | 'monthly' | 'quarterly' | 'annual'
    source    VARCHAR,
    PRIMARY KEY (date, metric)
)
"""

UPSERT_SQL = """
INSERT INTO macro_data (date, metric, value, unit, frequency, source)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT (date, metric) DO UPDATE SET
    value = COALESCE(EXCLUDED.value, macro_data.value)
"""

# ── Helpers ────────────────────────────────────────────────────────────────────
def _sf(v):
    try:
        import math
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 4)
    except Exception:
        return None

def upsert_rows(con, rows: list[tuple]):
    """rows: (date, metric, value, unit, frequency, source)"""
    valid = [(str(r[0]), r[1], _sf(r[2]), r[3], r[4], r[5]) for r in rows if r[2] is not None]
    if valid:
        con.executemany(UPSERT_SQL, valid)
    return len(valid)

# ── PART 1: Daily market prices via yfinance ───────────────────────────────────
YFINANCE_SERIES = {
    # ticker           metric                 unit        note
    "USDINR=X":      ("usd_inr",             "INR/USD",  "daily"),
    "BZ=F":          ("brent_crude_usd",      "USD/bbl",  "daily"),
    "CL=F":          ("wti_crude_usd",        "USD/bbl",  "daily"),
    "GC=F":          ("gold_usd",             "USD/oz",   "daily"),
    "^NSEI":         ("nifty50",              "index",    "daily"),
    "^BSESN":        ("bse_sensex",           "index",    "daily"),
    "^INDIAVIX":     ("india_vix",            "index",    "daily"),
}

def fetch_prices(con, start="1990-01-01"):
    print("\n── Daily market prices (yfinance) ────────────────────────────")
    total = 0

    # Fetch all tickers in one batch call
    tickers = list(YFINANCE_SERIES.keys())
    print(f"  Downloading {len(tickers)} series from {start} …")
    try:
        data = yf.download(tickers, start=start, auto_adjust=True, progress=False)
        close = data["Close"] if "Close" in data else data
    except Exception as e:
        print(f"  ⚠️  Batch download failed: {e} — falling back to individual downloads")
        close = pd.DataFrame()

    for ticker, (metric, unit, freq) in YFINANCE_SERIES.items():
        try:
            if ticker in close.columns:
                series = close[ticker].dropna()
            else:
                series = yf.download(ticker, start=start, auto_adjust=True,
                                     progress=False)["Close"].dropna()
            rows = [(d.date(), metric, v, unit, freq, "yfinance")
                    for d, v in series.items()]
            n = upsert_rows(con, rows)
            total += n
            print(f"  ✅ {metric:<30} {n:>7,} rows  ({series.index[0].date()} → {series.index[-1].date()})")
        except Exception as e:
            print(f"  ❌ {metric:<30} {e}")

    # Compute gold_inr = gold_usd × usd_inr (daily join)
    print("  Computing gold_inr …")
    try:
        gold_rows = con.execute("""
            SELECT g.date, g.value * u.value as gold_inr
            FROM macro_data g JOIN macro_data u ON g.date = u.date
            WHERE g.metric = 'gold_usd' AND u.metric = 'usd_inr'
        """).fetchall()
        gold_inr_rows = [(r[0], "gold_inr", r[1], "INR/oz", "daily", "computed") for r in gold_rows]
        n = upsert_rows(con, gold_inr_rows)
        total += n
        print(f"  ✅ {'gold_inr':<30} {n:>7,} rows")
    except Exception as e:
        print(f"  ❌ gold_inr: {e}")

    con.commit()
    print(f"  Total rows upserted: {total:,}")
    return total


# ── PART 2: Economic indicators via World Bank API ─────────────────────────────
WB_BASE = "https://api.worldbank.org/v2/country/{country}/indicator/{indicator}"
WB_PARAMS = {"format": "json", "per_page": 1000, "mrv": 60}

WB_SERIES = [
    # country  indicator                    metric                    unit       freq
    ("IN",  "FP.CPI.TOTL.ZG",    "india_cpi_yoy",          "% YoY",    "annual"),
    ("IN",  "NY.GDP.MKTP.CD",    "india_gdp_usd_bn",       "USD bn",   "annual"),
    ("IN",  "NY.GDP.MKTP.KD.ZG", "india_gdp_growth_pct",   "% YoY",    "annual"),
    ("IN",  "NY.GDP.DEFL.KD.ZG", "india_wpi_proxy_pct",    "% YoY",    "annual"),  # GDP deflator as WPI proxy
    ("US",  "NY.GDP.MKTP.CD",    "us_gdp_usd_bn",          "USD bn",   "annual"),
    ("US",  "NY.GDP.MKTP.KD.ZG", "us_gdp_growth_pct",      "% YoY",    "annual"),
    ("US",  "SL.UEM.TOTL.ZS",    "us_unemployment_pct",    "%",        "annual"),
    ("US",  "FP.CPI.TOTL.ZG",    "us_cpi_yoy",             "% YoY",    "annual"),
    ("US",  "FR.INR.RINR",       "us_real_interest_rate",  "%",        "annual"),
]

def fetch_world_bank(con):
    print("\n── World Bank economic indicators ────────────────────────────")
    total = 0
    for country, indicator, metric, unit, freq in WB_SERIES:
        try:
            url = WB_BASE.format(country=country, indicator=indicator)
            resp = requests.get(url, params=WB_PARAMS, timeout=15)
            resp.raise_for_status()
            payload = resp.json()
            if len(payload) < 2 or not payload[1]:
                print(f"  ⚠️  {metric:<35} no data returned")
                continue
            rows = []
            for rec in payload[1]:
                if rec.get("value") is None:
                    continue
                yr = rec.get("date", "")
                try:
                    # World Bank annual: date is just "YYYY"
                    d = date(int(yr), 12, 31)
                except Exception:
                    continue
                val = float(rec["value"])
                if metric.endswith("_usd_bn"):
                    val = val / 1e9  # convert raw USD to billions
                rows.append((d, metric, val, unit, freq, "WorldBank"))
            n = upsert_rows(con, rows)
            total += n
            if rows:
                dates = [r[0] for r in rows]
                print(f"  ✅ {metric:<35} {n:>5} rows  ({min(dates)} → {max(dates)})")
            else:
                print(f"  ⚠️  {metric:<35} 0 valid rows")
            time.sleep(0.3)
        except Exception as e:
            print(f"  ❌ {metric:<35} {e}")

    con.commit()
    print(f"  Total rows upserted: {total:,}")
    return total


# ── PART 3: FRED — monthly US data (no API key needed for basic series) ────────
FRED_BASE = "https://api.stlouisfed.org/fred/series/observations"

FRED_SERIES = [
    # series_id       metric                    unit     freq
    ("FEDFUNDS",   "us_fed_rate_pct",        "%",     "monthly"),
    ("UNRATE",     "us_unemployment_pct_m",  "%",     "monthly"),
    ("CPIAUCSL",   "us_cpi_index",           "index", "monthly"),
    ("INDIRBY01POM156N", "india_repo_rate_pct", "%",  "monthly"),  # RBI repo rate via FRED
]

def fetch_fred(con, api_key: str = None):
    print("\n── FRED economic data ────────────────────────────────────────")
    if not api_key:
        # Try from environment
        api_key = os.environ.get("FRED_API_KEY", "").strip()
    if not api_key:
        print("  ⚠️  FRED_API_KEY not set — using World Bank for US rates instead.")
        print("      Get a free key at https://fredaccount.stlouisfed.org/login/secure/")
        print("      Then set: export FRED_API_KEY=your_key_here")
        return 0

    total = 0
    for series_id, metric, unit, freq in FRED_SERIES:
        try:
            resp = requests.get(FRED_BASE, params={
                "series_id":     series_id,
                "api_key":       api_key,
                "file_type":     "json",
                "observation_start": "1950-01-01",
                "limit":         10000,
            }, timeout=15)
            resp.raise_for_status()
            obs = resp.json().get("observations", [])
            rows = []
            for o in obs:
                if o.get("value") in (".", None, ""):
                    continue
                try:
                    d = date.fromisoformat(o["date"])
                    # Use last day of month for monthly
                    import calendar
                    last_day = calendar.monthrange(d.year, d.month)[1]
                    d = date(d.year, d.month, last_day)
                    rows.append((d, metric, float(o["value"]), unit, freq, f"FRED/{series_id}"))
                except Exception:
                    continue
            n = upsert_rows(con, rows)
            total += n
            if rows:
                dates = [r[0] for r in rows]
                print(f"  ✅ {metric:<35} {n:>5} rows  ({min(dates)} → {max(dates)})")
            time.sleep(0.2)
        except Exception as e:
            print(f"  ❌ {metric:<35} {e}")

    con.commit()
    print(f"  Total rows upserted: {total:,}")
    return total


# ── PART 4: RBI Repo rate history (hardcoded milestones + yfinance proxy) ──────
# Source: RBI policy rate announcements (official, publicly known)
RBI_REPO_HISTORY = [
    # (from_date, rate_pct)  — rate held until next entry
    ("2000-06-21",  9.00), ("2001-02-28",  8.50), ("2001-10-23",  8.00),
    ("2002-10-30",  7.50), ("2003-08-25",  7.00), ("2004-04-01",  6.00),
    ("2005-10-26",  6.25), ("2006-01-24",  6.50), ("2006-06-08",  6.75),
    ("2006-07-25",  7.00), ("2006-10-31",  7.25), ("2007-03-30",  7.50),
    ("2007-06-29",  7.75), ("2008-06-12",  8.00), ("2008-07-25",  8.50),
    ("2008-11-03",  8.00), ("2008-12-08",  6.50), ("2009-01-02",  5.50),
    ("2009-03-05",  5.00), ("2009-04-21",  4.75), ("2010-02-16",  5.00),
    ("2010-03-19",  5.25), ("2010-04-20",  5.50), ("2010-07-02",  5.75),
    ("2010-07-27",  6.00), ("2010-09-16",  6.25), ("2010-11-02",  6.50),
    ("2011-01-25",  6.75), ("2011-03-17",  7.25), ("2011-05-03",  7.50),
    ("2011-06-16",  7.75), ("2011-07-26",  8.00), ("2011-10-25",  8.50),
    ("2012-04-17",  8.00), ("2013-05-03",  7.50), ("2013-06-17",  7.25),
    ("2014-01-28",  8.00), ("2014-06-03",  8.00), ("2015-01-15",  7.75),
    ("2015-03-04",  7.50), ("2015-06-02",  7.25), ("2015-09-29",  6.75),
    ("2016-04-05",  6.50), ("2016-10-04",  6.25), ("2017-08-02",  6.00),
    ("2018-06-06",  6.25), ("2018-08-01",  6.50), ("2019-02-07",  6.25),
    ("2019-04-04",  6.00), ("2019-06-06",  5.75), ("2019-08-07",  5.40),
    ("2019-10-04",  5.15), ("2020-03-27",  4.40), ("2020-05-22",  4.00),
    ("2022-05-04",  4.40), ("2022-06-08",  4.90), ("2022-08-05",  5.40),
    ("2022-09-30",  5.90), ("2022-12-07",  6.25), ("2023-02-08",  6.50),
    ("2025-02-07",  6.25), ("2025-04-09",  6.00),
]

def insert_rbi_repo(con):
    print("\n── RBI Repo rate (hardcoded milestones) ──────────────────────")
    rows = []
    for i, (from_str, rate) in enumerate(RBI_REPO_HISTORY):
        from_date = date.fromisoformat(from_str)
        # Next change date
        if i + 1 < len(RBI_REPO_HISTORY):
            to_date = date.fromisoformat(RBI_REPO_HISTORY[i + 1][0])
        else:
            to_date = date.today()

        # Insert one row per month (last day) in the range
        import calendar
        cur = date(from_date.year, from_date.month,
                   calendar.monthrange(from_date.year, from_date.month)[1])
        while cur <= to_date:
            rows.append((cur, "india_repo_rate_pct", rate, "%", "monthly", "RBI"))
            # Advance to next month
            if cur.month == 12:
                cur = date(cur.year + 1, 1, 31)
            else:
                next_m = cur.month + 1
                last_d = calendar.monthrange(cur.year, next_m)[1]
                cur = date(cur.year, next_m, last_d)

    n = upsert_rows(con, rows)
    con.commit()
    print(f"  ✅ india_repo_rate_pct          {n:>7,} rows  (2000 → present)")
    return n


# ── PART 5: Status report ──────────────────────────────────────────────────────
def print_status(con):
    print("\n" + "=" * 65)
    print("  MACRO DATA TABLE STATUS")
    print("=" * 65)
    try:
        total = con.execute("SELECT COUNT(*) FROM macro_data").fetchone()[0]
        metrics = con.execute("""
            SELECT metric, COUNT(*) as rows, MIN(date), MAX(date), frequency, source
            FROM macro_data GROUP BY metric, frequency, source ORDER BY frequency, metric
        """).fetchall()
        print(f"\n  Total rows: {total:,}\n")
        print(f"  {'Metric':<35} {'Rows':>7}  {'From':<12} {'To':<12}  Freq")
        print(f"  {'-'*35} {'-'*7}  {'-'*12} {'-'*12}  ----")
        for r in metrics:
            print(f"  {r[0]:<35} {r[1]:>7,}  {str(r[2]):<12} {str(r[3]):<12}  {r[4]}")
    except Exception:
        print("  macro_data table does not exist yet — run without --status first.")
    print()


# ── Main ───────────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser(description="Build/refresh macro_data table.")
    ap.add_argument("--prices-only", action="store_true", help="Only fetch daily market prices")
    ap.add_argument("--econ-only",   action="store_true", help="Only fetch economic indicators")
    ap.add_argument("--status",      action="store_true", help="Show table stats only")
    ap.add_argument("--fred-key",    default="",          help="FRED API key (optional)")
    ap.add_argument("--start",       default="1990-01-01",help="Start date for price history")
    ap.add_argument("--db",          default="",          help="Path to DB file")
    args = ap.parse_args()

    db_path = Path(args.db) if args.db else find_db()
    print(f"DB: {db_path}")

    try:
        con = duckdb.connect(str(db_path))
    except Exception as e:
        if "lock" in str(e).lower():
            print("\n❌  DB locked — stop stock_server.py first.\n")
        else:
            print(f"\n❌  {e}\n")
        sys.exit(1)

    # Create table if needed
    con.execute(CREATE_TABLE)
    con.commit()

    if args.status:
        print_status(con)
        con.close()
        return

    if not args.econ_only:
        fetch_prices(con, start=args.start)

    if not args.prices_only:
        fetch_world_bank(con)
        fred_key = args.fred_key or os.environ.get("FRED_API_KEY", "")
        fetch_fred(con, api_key=fred_key)
        insert_rbi_repo(con)

    print_status(con)
    con.close()
    print("✅  Done. Restart stock_server.py and era-server after running.")
    print("\nTip: add FRED_API_KEY to ~/Desktop/ERA/.env for monthly US rate data.")
    print("     Get free key at: https://fredaccount.stlouisfed.org/login/secure/")


if __name__ == "__main__":
    main()
