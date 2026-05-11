#!/usr/bin/env python3
"""
build_indices.py — NSE Sector Index Data Builder
=================================================
Fetches and stores:
  1. index_metadata    — display name, yfinance ticker per index
  2. index_constituents— constituent list with DB-computed weights
  3. index_prices      — full daily close history for each index (from yfinance)

Constituent source priority:
  1. archives.nseindia.com CSV (works for broad + some sector indices)
  2. Hardcoded fallback (updated April 2026; changes only at quarterly reconstitution)

Usage (run from ERA/ directory):
  python3 era-agentic/build_indices.py              # full fetch
  python3 era-agentic/build_indices.py --prices     # refresh prices only (~2 min)
  python3 era-agentic/build_indices.py --constituents # refresh constituent lists only
  python3 era-agentic/build_indices.py --status     # show DB state
"""

import io, os, sys, time, argparse, warnings
warnings.filterwarnings("ignore")

# ── Dependency bootstrap ──────────────────────────────────────────────────────
def _pip(*args):
    import subprocess
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "--quiet", "--break-system-packages", *args],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

for _pkg, _imp in [("duckdb","duckdb"), ("pandas","pandas"),
                   ("requests","requests"), ("yfinance","yfinance")]:
    try:
        __import__(_imp)
    except ImportError:
        print(f"   Installing {_pkg}…", flush=True)
        _pip(_pkg)

import duckdb, pandas as pd, requests as req
from datetime import datetime, date

# ── Config ────────────────────────────────────────────────────────────────────
DB_PATH = os.path.join(os.path.dirname(__file__), "..", "india_market.duckdb")
DB_PATH = os.path.normpath(DB_PATH)

NSE_BASE = "https://archives.nseindia.com/content/indices"
NSE_HDR  = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Referer": "https://www.nseindia.com/",
    "Accept":  "text/html,application/xhtml+xml,*/*",
}

# ─────────────────────────────────────────────────────────────────────────────
# Index registry: (index_symbol, display_name, yf_ticker, nse_csv_filename)
# nse_csv_filename — tried at archives.nseindia.com first; None = skip URL fetch
# ─────────────────────────────────────────────────────────────────────────────
INDICES = [
    ("NIFTY50",    "Nifty 50",          "^NSEI",       "ind_nifty50list.csv"),
    ("BANKNIFTY",  "Nifty Bank",        "^NSEBANK",    "ind_niftybanklist.csv"),
    ("NIFTYIT",    "Nifty IT",          "^CNXIT",      "ind_niftyitlist.csv"),
    ("NIFTYFMCG",  "Nifty FMCG",        "^CNXFMCG",    "ind_niftyfmcglist.csv"),
    ("NIFTYAUTO",  "Nifty Auto",        "^CNXAUTO",    "ind_niftyautolist.csv"),
    ("NIFTYPHARMA","Nifty Pharma",      "^CNXPHARMA",  "ind_niftypharmalist.csv"),
    ("NIFTYMETAL", "Nifty Metal",       "^CNXMETAL",   "ind_niftymetallist.csv"),
    ("NIFTYREALTY","Nifty Realty",      "^CNXREALTY",  "ind_niftyrealtylist.csv"),
    ("NIFTYENERGY","Nifty Energy",      "^CNXENERGY",  "ind_niftyenergylist.csv"),
    ("PSUBANK",    "Nifty PSU Bank",    "^CNXPSUBANK", "ind_niftypsubanklist.csv"),
    ("NIFTYINFRA", "Nifty Infra",       "^CNXINFRA",   "ind_niftyinfralist.csv"),
    # Midcap 100 + Smallcap 100 excluded from price fetch:
    # yfinance has no reliable historical data for either index under any known ticker.
    # Constituent data is still stored for EPS aggregation.
]

# ─────────────────────────────────────────────────────────────────────────────
# Hardcoded fallback constituents (April 2026 composition)
# Used when NSE archives don't have the CSV for a given index.
# Update after each quarterly reconstitution (Jan/Apr/Jul/Oct).
# ─────────────────────────────────────────────────────────────────────────────
HARDCODED = {
    "BANKNIFTY": [
        "HDFCBANK","ICICIBANK","SBIN","AXISBANK","KOTAKBANK",
        "INDUSINDBK","AUBANK","BANDHANBNK","FEDERALBNK",
        "IDFCFIRSTB","PNB","BANKBARODA",
    ],
    "NIFTYIT": [
        "TCS","INFY","HCLTECH","WIPRO","TECHM",
        "LTIM","MPHASIS","COFORGE","PERSISTENT","OFSS",
    ],
    "NIFTYFMCG": [
        "HINDUNILVR","ITC","NESTLEIND","BRITANNIA","DABUR",
        "GODREJCP","MARICO","EMAMILTD","COLPAL","TATACONSUM",
        "VBL","RADICO","UBL","MCDOWELL-N","PGHH",
    ],
    "NIFTYAUTO": [
        "MARUTI","M&M","TATAMOTORS","BAJAJ-AUTO","EICHERMOT",
        "HEROMOTOCO","TVSMOTOR","BOSCHLTD","MOTHERSON","BHARATFORG",
        "APOLLOTYRE","BALKRISIND","EXIDEIND","MRF","TIINDIA",
    ],
    "NIFTYPHARMA": [
        "SUNPHARMA","CIPLA","DRREDDY","DIVISLAB","LUPIN",
        "TORNTPHARM","AUROPHARMA","GLENMARK","BIOCON","ALKEM",
        "IPCALAB","ABBOTINDIA","PFIZER","AJANTPHARM","NATCO",
        "GRANULES","LAURUSLABS","LALPATHLAB","METROPOLIS","FORTIS",
    ],
    "NIFTYMETAL": [
        "TATASTEEL","JSWSTEEL","HINDALCO","VEDL","SAIL",
        "NATIONALUM","HINDZINC","APLAPOLLO","RATNAMANI","WELCORP",
        "NMDC","COALINDIA","MOIL","JSWISPL","JINDALSTEL",
    ],
    "NIFTYREALTY": [
        "DLF","GODREJPROP","OBEROIRLTY","PRESTIGE","PHOENIXLTD",
        "SOBHA","LODHA","BRIGADE","SUNTECK","MAHLIFE",
    ],
    "NIFTYENERGY": [
        "RELIANCE","ONGC","POWERGRID","NTPC","BPCL",
        "GAIL","IOC","HINDPETRO","ADANIGREEN","ADANIENT",
    ],
    "PSUBANK": [
        "SBIN","PNB","BANKBARODA","CANBK","UNIONBANK",
        "INDIANB","BANKINDIA","CENTRALBK","UCOBANK","MAHABANK",
        "J&KBANK","IOB",
    ],
    "NIFTYINFRA": [
        "RELIANCE","ONGC","BHARTIARTL","POWERGRID","NTPC",
        "ADANIPORTS","BPCL","GAIL","IOC","HINDPETRO",
        "NHAI","ADANIENT","CESC","TORNTPOWER","TATAPOWER",
        "SIEMENS","ABB","BHEL","IRCON","RVNL",
        "AIAENG","TIINDIA","SCHAEFFLER","GRINDWELL","KNRCON",
        "ASHOKA","SADBHAV","PNCINFRA","HCC","MTNL",
    ],
    "NIFTYMID100": [
        "ABCAPITAL","ACC","ASTRAL","AUROPHARMA","AUBANK",
        "BALKRISIND","BANDHANBNK","BATAINDIA","BEL","BHARATFORG",
        "BIOCON","BOSCHLTD","BRIGADE","CANBK","CHOLAFIN",
        "COFORGE","COLPAL","CONCOR","CUMMINSIND","DABUR",
        "DALBHARAT","DEEPAKNTR","DIXON","EMAMILTD","ESCORTS",
        "EXIDEIND","FEDERALBNK","GLENMARK","GODREJCP","GODREJPROP",
        "GRANULES","GSPL","HAVELLS","HDFCAMC","HINDPETRO",
        "IDFCFIRSTB","IEX","IPCALAB","IRCTC","JKCEMENT",
        "JUBLFOOD","KANSAINER","KARURVYSYA","LALPATHLAB","LAURUSLABS",
        "LICHSGFIN","LINDEINDIA","LTTS","LUPIN","M&MFIN",
        "MANAPPURAM","MARICO","MFSL","MOTHERSON","MPHASIS",
        "MRF","NATIONALUM","NAUKRI","NMDC","OBEROIRLTY",
        "OFSS","PAGEIND","PERSISTENT","PHOENIXLTD","PIIND",
        "PRESTIGE","RADICO","RAJESHEXPO","RAMCOCEM","SAIL",
        "SCHAEFFLER","SHYAMMETL","SIEMENS","SOBHA","SYNGENE",
        "TATACOMM","TIINDIA","TORNTPHARM","TRENT","UNIONBANK",
        "UCOBANK","UPL","VBL","VOLTAS","WELCORP",
        "WHIRLPOOL","ZYDUSLIFE","AARTIIND","AFFLE","AJANTPHARM",
        "ALKEM","APOLLOHOSP","ASHOKLEY","ASTERDM","ATUL",
    ],
    "NIFTYSML100": [
        "AAVAS","AIAENG","AJANTPHARM","AKZOINDIA","ALKEM",
        "AMRUTANJAN","ANANTRAJ","APTUS","ARCHIES","ARVINDFASN",
        "ASAHIINDIA","ASHOKA","ASTERDM","ATUL","AVANTIFEED",
        "BASF","BBOX","BBTC","BEML","BLKASHYAP",
        "BOROLTD","BORORENEW","CAPACITE","CARERATING","CDSL",
        "CERA","CHALET","CHOLAHLDNG","CITYUNIONBK","CMSINFO",
        "COCHINSHIP","CONFIPET","CRAFTSMAN","CSBBANK","CUMMINSIND",
        "DATAPATTNS","DBREALTY","DCB","DCMSHRIRAM","DEEPAKFERT",
        "DELTA","DHANI","DMART","DOMS","DRREDDY",
        "ECLERX","EIDPARRY","ELIN","EMKAY","EPIGRAL",
        "EQUITASBNK","ESABINDIA","ETHOS","EUROBOND","FINEORG",
        "FINPIPE","FIRSTCRY","FMGOETZE","GABRIEL","GICRE",
        "GLAND","GLAXO","GLOBUSSPR","GNFC","GODFRYPHLP",
        "GPIL","GREAVESCOT","GREENPANEL","GRINDWELL","GUJALKALI",
        "GULFOILLUB","HAPPSTMNDS","HEG","HFCL","HIKAL",
        "HINDCOPPER","HONASA","IBULHSGFIN","ICICIGI","IDEAFORGE",
        "IFBIND","IMAGICAA","INDHOTEL","INDIGO","INOXWIND",
        "INTELLECT","IOB","IRCON","IRFC","ITI",
    ],
}

# ─────────────────────────────────────────────────────────────────────────────
# DB init
# ─────────────────────────────────────────────────────────────────────────────
def get_db(read_only=False):
    return duckdb.connect(DB_PATH, read_only=read_only)

def init_tables():
    con = get_db()
    con.execute("""
        CREATE TABLE IF NOT EXISTS index_metadata (
            index_symbol   TEXT PRIMARY KEY,
            display_name   TEXT,
            yf_ticker      TEXT,
            nse_csv_file   TEXT,
            n_constituents INTEGER,
            price_from     DATE,
            price_to       DATE,
            updated_date   DATE
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS index_constituents (
            index_symbol  TEXT NOT NULL,
            symbol        TEXT NOT NULL,
            company_name  TEXT,
            isin          TEXT,
            weight_pct    DOUBLE,
            as_of_date    DATE,
            PRIMARY KEY (index_symbol, symbol)
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS index_prices (
            index_symbol  TEXT NOT NULL,
            date          DATE NOT NULL,
            open          DOUBLE,
            high          DOUBLE,
            low           DOUBLE,
            close         DOUBLE,
            PRIMARY KEY (index_symbol, date)
        )
    """)
    con.close()
    print("✅  Tables ready (index_metadata, index_constituents, index_prices)", flush=True)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────
def _is_real_csv(text: str) -> bool:
    """Return True if response text looks like a CSV, not an HTML/JS page."""
    # niftyindices.com returns JS/ASP.NET; NSE archives returns proper CSV
    first_500 = text[:500].strip().lower()
    bad_signs = ["<html", "<!doctype", "var __", "function(", "window.", "document."]
    return not any(s in first_500 for s in bad_signs)


def _try_fetch_csv(url: str) -> pd.DataFrame | None:
    """
    Try to fetch a CSV from url. Returns a DataFrame if successful, None if the
    response is not a valid CSV (e.g. HTML anti-scraping page).
    """
    try:
        r = req.get(url, headers=NSE_HDR, timeout=20)
        if not r.ok:
            return None
        if not _is_real_csv(r.text):
            return None
        # NSE sector CSVs sometimes have a 1-5 row preamble before the header
        lines = r.text.splitlines()
        skip  = 0
        for i, line in enumerate(lines):
            low = line.lower()
            if "symbol" in low or "company name" in low:
                skip = i
                break
        df = pd.read_csv(io.StringIO(r.text), skiprows=skip)
        df.columns = [c.strip() for c in df.columns]
        return df
    except Exception:
        return None


def _compute_weights(con, symbols: list) -> dict:
    """
    Return {symbol: weight_pct} based on a 3-tier market-cap proxy.

    Tier 1 (positive EPS): (close / eps) * net_profit  — most accurate
    Tier 2 (loss-making):  close * shares_outstanding  — for -ve EPS companies with shares data
    Tier 3 (no financials): close alone                — last resort for newly listed / unscraped
    All tiers are normalised together so the total sums to 100%.
    """
    if not symbols:
        return {}
    ph = ",".join([f"'{s}'" for s in symbols])

    # Tier 1: positive-EPS companies
    rows_t1 = con.execute(f"""
        WITH latest_fin AS (
            SELECT f.symbol,
                   arg_max(f.net_profit, f.year) AS net_profit,
                   arg_max(f.eps,        f.year) AS eps
            FROM   financials f
            WHERE  f.symbol IN ({ph})
              AND  f.period='annual' AND f.quarter=0
              AND  f.eps IS NOT NULL AND f.eps > 0
              AND  f.net_profit IS NOT NULL AND f.net_profit > 0
            GROUP  BY f.symbol
        ),
        latest_px AS (
            SELECT symbol, arg_max(close, date) AS close
            FROM   prices WHERE symbol IN ({ph}) GROUP BY symbol
        )
        SELECT f.symbol, (lp.close / f.eps) * f.net_profit AS mktcap_proxy
        FROM   latest_fin f
        JOIN   latest_px  lp ON lp.symbol = f.symbol
        WHERE  lp.close > 0
    """).fetchall()
    covered = {r[0] for r in rows_t1}

    # Tier 2: loss-making companies — use shares_outstanding × price
    remaining_t2 = [s for s in symbols if s not in covered]
    rows_t2 = []
    if remaining_t2:
        ph2 = ",".join([f"'{s}'" for s in remaining_t2])
        rows_t2 = con.execute(f"""
            WITH latest_shares AS (
                SELECT f.symbol, arg_max(f.shares_outstanding, f.year) AS shares
                FROM   financials f
                WHERE  f.symbol IN ({ph2})
                  AND  f.period='annual' AND f.quarter=0
                  AND  f.shares_outstanding IS NOT NULL AND f.shares_outstanding > 0
                GROUP  BY f.symbol
            ),
            latest_px AS (
                SELECT symbol, arg_max(close, date) AS close
                FROM   prices WHERE symbol IN ({ph2}) GROUP BY symbol
            )
            SELECT s.symbol, (s.shares * lp.close) / 1e7 AS mktcap_proxy
            FROM   latest_shares s
            JOIN   latest_px lp ON lp.symbol = s.symbol
            WHERE  lp.close > 0
        """).fetchall()
        covered |= {r[0] for r in rows_t2}

    # Tier 3: no financials at all — price only (equal-weight proxy among unknowns)
    # Scale by a typical midcap P/E (~25) so Tier-3 values are roughly in ₹ Cr ballpark.
    remaining_t3 = [s for s in symbols if s not in covered]
    rows_t3 = []
    if remaining_t3:
        ph3 = ",".join([f"'{s}'" for s in remaining_t3])
        rows_t3 = con.execute(f"""
            SELECT symbol, arg_max(close, date) * 25 AS mktcap_proxy
            FROM   prices WHERE symbol IN ({ph3}) GROUP BY symbol
        """).fetchall()

    all_rows = rows_t1 + rows_t2 + rows_t3
    total = sum(r[1] for r in all_rows if r[1] and r[1] > 0)
    return {r[0]: round(r[1] / total * 100, 3) if total else None for r in all_rows}


def _store_constituents(con, idx_sym: str, display_name: str,
                        yf_ticker: str, csv_file: str,
                        rows_data: list, today: date, source: str):
    """Write constituent rows to DB and update index_metadata."""
    n = len(rows_data)
    con.execute(f"DELETE FROM index_constituents WHERE index_symbol=?", [idx_sym])
    con.executemany("""
        INSERT OR REPLACE INTO index_constituents
            (index_symbol, symbol, company_name, isin, weight_pct, as_of_date)
        VALUES (?,?,?,?,?,?)
    """, rows_data)

    # Preserve existing price_from / price_to
    ex = con.execute(
        "SELECT price_from, price_to FROM index_metadata WHERE index_symbol=?", [idx_sym]
    ).fetchone()
    price_from = ex[0] if ex else None
    price_to   = ex[1] if ex else None

    con.execute("""
        INSERT OR REPLACE INTO index_metadata
            (index_symbol, display_name, yf_ticker, nse_csv_file,
             n_constituents, price_from, price_to, updated_date)
        VALUES (?,?,?,?,?,?,?,?)
    """, [idx_sym, display_name, yf_ticker, csv_file,
          n, price_from, price_to, today.isoformat()])

    print(f"   ✅  {display_name:<22} {n:3d} constituents [{source}]", flush=True)


# ─────────────────────────────────────────────────────────────────────────────
# Step 1 — Constituent lists
# ─────────────────────────────────────────────────────────────────────────────
def fetch_constituents():
    """Populate index_constituents from NSE archives (with hardcoded fallback)."""
    con   = get_db()
    today = date.today()

    db_symbols    = {r[0] for r in con.execute("SELECT symbol FROM companies").fetchall()}
    price_symbols = {r[0] for r in con.execute("SELECT DISTINCT symbol FROM prices").fetchall()}
    all_known     = db_symbols | price_symbols

    print("\n📥  Fetching constituent lists…", flush=True)

    for idx_sym, display_name, yf_ticker, csv_file in INDICES:
        rows_data = None
        source    = "?"

        # ── Attempt 1: NSE archives CSV ───────────────────────────────────────
        url = f"{NSE_BASE}/{csv_file}"
        df  = _try_fetch_csv(url)

        if df is not None:
            sym_col  = next((c for c in df.columns if "symbol"  in c.lower()), None)
            name_col = next((c for c in df.columns if "company" in c.lower()), None)
            isin_col = next((c for c in df.columns if "isin"    in c.lower()), None)

            if sym_col:
                df["_sym"]  = df[sym_col].astype(str).str.strip()
                df["_name"] = df[name_col].astype(str).str.strip() if name_col else ""
                df["_isin"] = df[isin_col].astype(str).str.strip() if isin_col else ""
                matched = df[df["_sym"].isin(all_known)]
                if not matched.empty:
                    wt_map    = _compute_weights(con, matched["_sym"].tolist())
                    rows_data = [
                        (idx_sym, row["_sym"], row["_name"], row["_isin"],
                         wt_map.get(row["_sym"]), today.isoformat())
                        for _, row in matched.iterrows()
                    ]
                    source = "NSE archives"

        # ── Attempt 2: hardcoded fallback ─────────────────────────────────────
        if rows_data is None and idx_sym in HARDCODED:
            syms = [s for s in HARDCODED[idx_sym] if s in all_known]
            if syms:
                # Look up company names from DB
                ph   = ",".join([f"'{s}'" for s in syms])
                name_map = {r[0]: r[1] for r in con.execute(
                    f"SELECT symbol, company_name FROM companies WHERE symbol IN ({ph})"
                ).fetchall()}
                wt_map    = _compute_weights(con, syms)
                rows_data = [
                    (idx_sym, s, name_map.get(s, ""), "",
                     wt_map.get(s), today.isoformat())
                    for s in syms
                ]
                source = "hardcoded"
            else:
                print(f"   ⚠️   {display_name}: none of the hardcoded symbols found in DB", flush=True)
                continue

        if rows_data is None:
            print(f"   ⚠️   {display_name}: no constituent data available — skipped", flush=True)
            continue

        _store_constituents(con, idx_sym, display_name, yf_ticker,
                            csv_file, rows_data, today, source)

    con.close()
    print("\n✅  Constituent fetch complete.", flush=True)


# ─────────────────────────────────────────────────────────────────────────────
# Step 2 — Index price history from yfinance
# ─────────────────────────────────────────────────────────────────────────────
def fetch_prices(start_year: int = 2000):
    try:
        import yfinance as yf
    except ImportError:
        _pip("yfinance"); import yfinance as yf

    con   = get_db()
    today = date.today()
    start = f"{start_year}-01-01"

    registered = con.execute(
        "SELECT index_symbol, display_name, yf_ticker FROM index_metadata ORDER BY index_symbol"
    ).fetchall()

    if not registered:
        print("⚠️  No indices in index_metadata. Run --constituents first.", flush=True)
        con.close(); return

    print(f"\n📡  Fetching index price history from yfinance ({start} → today)…", flush=True)
    print(f"   {len(registered)} indices\n", flush=True)

    for idx_sym, display_name, yf_ticker in registered:
        existing = con.execute(
            "SELECT MAX(date) FROM index_prices WHERE index_symbol=?", [idx_sym]
        ).fetchone()
        latest_in_db = existing[0] if existing else None

        fetch_from = start
        if latest_in_db:
            from datetime import timedelta
            fetch_from = (
                datetime.strptime(str(latest_in_db), "%Y-%m-%d") + timedelta(days=1)
            ).strftime("%Y-%m-%d")
            if fetch_from >= today.isoformat():
                total = con.execute(
                    "SELECT COUNT(*) FROM index_prices WHERE index_symbol=?", [idx_sym]
                ).fetchone()[0]
                print(f"   ✓   {display_name:<24} up to date ({total:,} rows)", flush=True)
                continue

        try:
            df = yf.download(
                yf_ticker, start=fetch_from, end=today.isoformat(),
                progress=False, auto_adjust=True, threads=False
            )
            if df.empty:
                print(f"   ⚠️   {display_name:<24} ({yf_ticker}): no data", flush=True)
                continue

            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            df = df.reset_index()
            df.columns = [c.lower() for c in df.columns]
            df = df.rename(columns={"date": "dt"})
            df["dt"] = pd.to_datetime(df["dt"]).dt.date

            rows = [
                (idx_sym, str(r["dt"]),
                 float(r["open"])  if pd.notna(r.get("open"))  else None,
                 float(r["high"])  if pd.notna(r.get("high"))  else None,
                 float(r["low"])   if pd.notna(r.get("low"))   else None,
                 float(r["close"]) if pd.notna(r.get("close")) else None)
                for _, r in df.iterrows()
            ]
            if rows:
                con.executemany("""
                    INSERT OR REPLACE INTO index_prices
                        (index_symbol, date, open, high, low, close)
                    VALUES (?,?,?,?,?,?)
                """, rows)
                con.execute("""
                    UPDATE index_metadata
                    SET price_from = (SELECT MIN(date) FROM index_prices WHERE index_symbol=?),
                        price_to   = (SELECT MAX(date) FROM index_prices WHERE index_symbol=?)
                    WHERE index_symbol = ?
                """, [idx_sym, idx_sym, idx_sym])
                total = con.execute(
                    "SELECT COUNT(*) FROM index_prices WHERE index_symbol=?", [idx_sym]
                ).fetchone()[0]
                print(f"   ✅  {display_name:<24} +{len(rows):,} rows → {total:,} total", flush=True)

        except Exception as e:
            print(f"   ❌  {display_name:<24} ({yf_ticker}): {e}", flush=True)

        time.sleep(0.5)

    con.close()
    print("\n✅  Index price fetch complete.", flush=True)


# ─────────────────────────────────────────────────────────────────────────────
# Status report
# ─────────────────────────────────────────────────────────────────────────────
def print_status():
    con = get_db(read_only=True)
    print("\n── Index Metadata ─────────────────────────────────────────────────────")
    rows = con.execute("""
        SELECT m.index_symbol, m.display_name, m.n_constituents,
               m.price_from, m.price_to,
               (SELECT COUNT(*) FROM index_prices p WHERE p.index_symbol=m.index_symbol)
        FROM index_metadata m ORDER BY m.index_symbol
    """).fetchall()

    if not rows:
        print("  (no indices stored yet)")
    else:
        print(f"  {'Symbol':<14} {'Name':<22} {'N':>4} {'Price From':>12} {'Price To':>12} {'Rows':>10}")
        print("  " + "-"*80)
        for r in rows:
            pf = str(r[3]) if r[3] else "—"
            pt = str(r[4]) if r[4] else "—"
            print(f"  {r[0]:<14} {r[1]:<22} {(r[2] or 0):>4} {pf:>12} {pt:>12} {r[5]:>10,}")

    print("\n── Constituents per index ─────────────────────────────────────────────")
    idx_list = con.execute("SELECT DISTINCT index_symbol FROM index_constituents ORDER BY index_symbol").fetchall()
    for (isym,) in idx_list:
        sample = con.execute(
            "SELECT symbol FROM index_constituents WHERE index_symbol=? ORDER BY weight_pct DESC NULLS LAST LIMIT 5",
            [isym]
        ).fetchall()
        syms = ", ".join(r[0] for r in sample)
        total_n = con.execute("SELECT COUNT(*) FROM index_constituents WHERE index_symbol=?", [isym]).fetchone()[0]
        print(f"  {isym:<14} ({total_n:2d}): {syms}…")

    con.close()


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="NSE Sector Index Data Builder")
    parser.add_argument("--constituents", action="store_true",
                        help="Refresh constituent lists only")
    parser.add_argument("--prices",       action="store_true",
                        help="Refresh index prices only (incremental)")
    parser.add_argument("--status",       action="store_true",
                        help="Print DB status and exit")
    args = parser.parse_args()

    print("="*60)
    print("  NSE Sector Index Builder")
    print(f"  DB: {DB_PATH}")
    print("="*60)

    init_tables()

    if args.status:
        print_status(); return

    do_constituents = args.constituents or not args.prices
    do_prices       = args.prices       or not args.constituents

    if do_constituents:
        fetch_constituents()

    if do_prices:
        fetch_prices()

    print_status()
    print("\n🎉  Done. Restart main.py (era-server) to reflect new data.\n")

if __name__ == "__main__":
    main()
