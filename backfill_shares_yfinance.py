"""
backfill_shares_yfinance.py
-----------------------------
Fetches shares_outstanding from yfinance for the ~47 symbols where
Screener.in financials are absent or EPS is NULL, making total_shares
in the shareholding table impossible to compute from our DB formula.

Writes to:
  1. financials.shares_outstanding  (latest annual row if it exists)
  2. shareholding.total_shares      (all quarters for that symbol)

Run from your terminal (stop stock_server.py first if running):
    python3 /Users/mukulpandit/Desktop/ERA/era-agentic/backfill_shares_yfinance.py
    python3 /Users/mukulpandit/Desktop/ERA/era-agentic/backfill_shares_yfinance.py --motherduck
"""
import os, sys, time, argparse
from pathlib import Path


TARGET_SYMBOLS = [
    # Category A — no financials scraped
    'ABB','ADVENTHTL','AVROIND','BAJAJINDEF','BLUSPRING','CPEDU','DCI','DCMSIL',
    'DIGITIDE','DJML','DSFCL','EMMBI','ENRIN','ESABINDIA','EUROBOND','FELDVR',
    'FOSECOIND','GENCON','GKENERGY','HEADSUP','KHAITANLTD','KRITINUT','KSR',
    'KWIL','LGHL','LLOYDSENGG','MAGNUM','MANORAMA','NBIFIN','ORTINGLOBE',
    'PFIZER','RETAIL','RPGLIFE','SILGO','SKFINDUS','SPLPETRO','SUDARCOLOR',
    'TIMKEN','TMCV','URAVIDEF','VASWANI','WEBELSOLAR',
    # Category B — financials exist but EPS NULL (demerged companies)
    'ABLBL','ITCHOTELS','JUBLCPL','STLNETWORK',
    # Category C — sign-mismatch data error, try yfinance anyway
    'ROSSTECH',
]


def fetch_shares(symbols: list) -> dict:
    """Return {symbol: shares_outstanding} from yfinance. Best-effort."""
    try:
        import yfinance as yf
    except ImportError:
        sys.exit("❌  yfinance not installed. Run: pip install yfinance")

    result = {}
    for sym in symbols:
        ticker_str = sym + '.NS'
        try:
            info = yf.Ticker(ticker_str).info
            shares = info.get('sharesOutstanding') or info.get('impliedSharesOutstanding')
            if shares and shares > 0:
                result[sym] = int(shares)
                print(f"  ✅  {sym:<15} {shares:>15,}")
            else:
                # Try fast_info as fallback
                fast = yf.Ticker(ticker_str).fast_info
                shares = getattr(fast, 'shares', None)
                if shares and shares > 0:
                    result[sym] = int(shares)
                    print(f"  ✅  {sym:<15} {int(shares):>15,}  (fast_info)")
                else:
                    print(f"  ⚠️   {sym:<15} no shares data")
        except Exception as e:
            print(f"  ❌  {sym:<15} {e}")
        time.sleep(0.4)   # polite pause

    return result


def apply_to_db(con, shares_map: dict, label: str):
    updated_fin = updated_sh = 0

    for sym, shares in shares_map.items():
        # Update financials.shares_outstanding for latest annual row if exists
        n = con.execute("""
            UPDATE financials
            SET shares_outstanding = ?
            WHERE symbol=? AND period='annual' AND quarter=0
              AND year = (SELECT MAX(year) FROM financials
                          WHERE symbol=? AND period='annual' AND quarter=0)
        """, [shares, sym, sym]).rowcount
        if n and n > 0:
            updated_fin += 1

        # Update all shareholding rows for this symbol
        n2 = con.execute(
            "UPDATE shareholding SET total_shares=? WHERE symbol=? AND total_shares IS NULL",
            [shares, sym]
        ).rowcount
        if n2 and n2 > 0:
            updated_sh += int(n2) if n2 != -1 else 0

    # Verify
    null_left = con.execute(
        "SELECT COUNT(*) FROM shareholding WHERE total_shares IS NULL"
    ).fetchone()[0]
    total = con.execute("SELECT COUNT(*) FROM shareholding").fetchone()[0]

    print(f"\n  [{label}] financials updated: {updated_fin}  shareholding rows filled: {updated_sh}")
    print(f"  [{label}] total_shares NULL remaining: {null_left}/{total:,}  ({null_left/total*100:.1f}%)")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--motherduck", action="store_true")
    args = parser.parse_args()

    print(f"\n── Fetching shares_outstanding from yfinance ({len(TARGET_SYMBOLS)} symbols) ──")
    shares_map = fetch_shares(TARGET_SYMBOLS)
    print(f"\n  Got data for {len(shares_map)}/{len(TARGET_SYMBOLS)} symbols\n")

    if not shares_map:
        print("Nothing to update.")
        return

    import duckdb

    local_db = Path(__file__).parent.parent / "india_market.duckdb"
    if not local_db.exists():
        sys.exit(f"❌  Local DB not found: {local_db}")

    print("── Local DB ──────────────────────────────────────────────────────────")
    con = duckdb.connect(str(local_db))
    apply_to_db(con, shares_map, "Local")
    con.close()

    if args.motherduck:
        env = Path(__file__).parent / "era-server" / ".env"
        if env.exists():
            with open(env) as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, _, v = line.partition("=")
                    k = k.strip(); v = v.strip().strip('"').strip("'")
                    if k and k not in os.environ:
                        os.environ[k] = v
        token = os.getenv("MOTHERDUCK_TOKEN", "").strip()
        db    = os.getenv("MOTHERDUCK_DB", "india_market").strip()
        if not token:
            sys.exit("❌  MOTHERDUCK_TOKEN not set")
        os.environ["motherduck_token"] = token
        print(f"\n── MotherDuck: md:{db} ────────────────────────────────────────────")
        con_md = duckdb.connect(f"md:{db}")
        apply_to_db(con_md, shares_map, "MotherDuck")
        con_md.close()

    print("\n✅  Done.")


if __name__ == "__main__":
    main()
