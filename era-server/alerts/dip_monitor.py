"""
dip_monitor.py — Intraday Buy-the-Dip monitor.
Runs every 15 min during market hours. Detects stock-specific
dips (not market-wide selloffs) in the quality universe.
Sends WhatsApp alerts with valuation context.

State file: /tmp/era_dip_alerts.json  (tracks cooldowns)
"""

import os, sys, json, yaml
from datetime import datetime, timedelta
import pytz

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from alerts.stock_picker import quality_universe
from alerts.notifier     import send_whatsapp, send_email

_CFG_PATH    = os.path.join(os.path.dirname(__file__), "config.yaml")
_STATE_FILE  = "/tmp/era_dip_alerts.json"
_IST         = pytz.timezone("Asia/Kolkata")

# NSE holidays 2026 (YYYY-MM-DD) — keep in sync with update_daily.sh
_NSE_HOLIDAYS = {
    "2026-01-26","2026-02-26","2026-03-20","2026-04-02",
    "2026-04-03","2026-04-14","2026-05-01","2026-06-24",
    "2026-08-15","2026-08-24","2026-10-02","2026-10-22",
    "2026-10-23","2026-11-05","2026-12-25",
}


def load_cfg() -> dict:
    with open(_CFG_PATH) as f:
        return yaml.safe_load(f)


def is_market_hours(cfg: dict) -> bool:
    now  = datetime.now(_IST)
    # Weekends
    if now.weekday() >= 5:
        return False
    # NSE holidays
    if now.strftime("%Y-%m-%d") in _NSE_HOLIDAYS:
        return False
    open_t  = datetime.strptime(cfg["dip_monitor"]["market_open_ist"],  "%H:%M").time()
    close_t = datetime.strptime(cfg["dip_monitor"]["market_close_ist"], "%H:%M").time()
    return open_t <= now.time() <= close_t


def load_state() -> dict:
    if os.path.exists(_STATE_FILE):
        try:
            with open(_STATE_FILE) as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_state(state: dict):
    with open(_STATE_FILE, "w") as f:
        json.dump(state, f)


def already_alerted(symbol: str, cooldown_hours: int, state: dict) -> bool:
    ts = state.get(symbol)
    if not ts:
        return False
    last = datetime.fromisoformat(ts)
    return datetime.utcnow() - last < timedelta(hours=cooldown_hours)


def get_nifty_change() -> float | None:
    """Return today's % change in Nifty 50 vs yesterday's close."""
    try:
        import yfinance as yf
        h = yf.Ticker("^NSEI").history(period="2d", interval="1d")
        if len(h) < 2:
            return None
        prev = float(h["Close"].iloc[-2])
        last = float(h["Close"].iloc[-1])
        return round((last - prev) / prev * 100, 2)
    except Exception as e:
        print(f"[dip_monitor] Nifty fetch error: {e}")
        return None


def get_current_prices(symbols: list[str]) -> dict[str, dict]:
    """
    Fetch today's open + current price for a batch of NSE symbols.
    Returns {symbol: {open, current, chg_pct}}
    """
    import yfinance as yf
    ns_syms = [s + ".NS" for s in symbols]
    result  = {}
    try:
        data = yf.download(
            ns_syms,
            period="1d",
            interval="5m",
            progress=False,
            group_by="ticker",
        )
        for sym, ns in zip(symbols, ns_syms):
            try:
                df = data[ns] if ns in data.columns.get_level_values(0) else data
                if df is None or df.empty:
                    continue
                open_p = float(df["Open"].iloc[0])
                cur_p  = float(df["Close"].dropna().iloc[-1])
                chg    = round((cur_p - open_p) / open_p * 100, 2) if open_p else None
                result[sym] = {"open": round(open_p, 2), "current": round(cur_p, 2), "chg_pct": chg}
            except Exception:
                pass
    except Exception as e:
        print(f"[dip_monitor] yfinance batch error: {e}")
    return result


def format_alert(stock: dict, price_data: dict, nifty_chg: float | None) -> str:
    sym   = stock["symbol"]
    pd    = price_data[sym]
    chg   = pd["chg_pct"]
    nifty = f"{nifty_chg:+.1f}%" if nifty_chg is not None else "?"

    lines = [
        f"🔔 *ERA Dip Alert — {sym}*",
        f"",
        f"📉 Down *{chg:.1f}%* today (Nifty: {nifty})",
        f"💰 Current: ₹{pd['current']} | Open: ₹{pd['open']}",
        f"",
        f"*{stock['company_name']}*",
        f"Sector: {stock.get('sector','N/A')}",
        f"",
        f"📊 *Fundamentals*",
        f"  PE:         {stock['pe']}x",
        f"  ROE:        {stock['roe']}%",
        f"  D/E:        {stock['de_ratio']}x",
        f"  PAT Margin: {stock['pat_margin']}%",
        f"  Mkt Cap:    ₹{stock['market_cap_cr']:,.0f} Cr",
        f"  vs 52W High: {stock['pct_from_52w_high']}%",
        f"",
        f"_Fundamentals intact. Stock-specific dip — worth a look._",
        f"_Not investment advice._",
    ]
    return "\n".join(lines)


def run():
    cfg = load_cfg()
    dm  = cfg["dip_monitor"]

    if not dm["enabled"]:
        print("[dip_monitor] Disabled in config — exiting")
        return

    if not is_market_hours(cfg):
        print(f"[dip_monitor] Outside market hours — exiting ({datetime.now(_IST).strftime('%H:%M IST')})")
        return

    print(f"[dip_monitor] Running — {datetime.now(_IST).strftime('%Y-%m-%d %H:%M IST')}")

    # Load cooldown state
    state = load_state()
    cooldown_hrs = dm["dip_triggers"]["cooldown_hours"]

    # Fetch quality universe from DB
    print("[dip_monitor] Loading quality universe…")
    universe = quality_universe(dm["quality_universe"])
    symbols  = [s["symbol"] for s in universe]
    print(f"[dip_monitor] Universe: {len(symbols)} stocks")

    if not symbols:
        print("[dip_monitor] Empty universe — check DB / config thresholds")
        return

    # Check Nifty
    nifty_chg = get_nifty_change()
    print(f"[dip_monitor] Nifty change: {nifty_chg}%")

    max_nifty_drop = dm["dip_triggers"]["max_nifty_drop_pct"]
    if nifty_chg is not None and nifty_chg <= -max_nifty_drop:
        print(f"[dip_monitor] Market-wide selloff (Nifty {nifty_chg}%) — skipping all alerts")
        return

    # Fetch intraday prices in batches of 100
    min_drop = dm["dip_triggers"]["min_drop_pct"]
    stock_map = {s["symbol"]: s for s in universe}
    alerts_sent = 0

    batch_size = 100
    for i in range(0, len(symbols), batch_size):
        batch  = symbols[i:i + batch_size]
        prices = get_current_prices(batch)

        for sym, pd in prices.items():
            if pd["chg_pct"] is None:
                continue
            if pd["chg_pct"] > -min_drop:
                continue  # not enough of a dip
            if already_alerted(sym, cooldown_hrs, state):
                print(f"[dip_monitor] {sym} in cooldown — skipping")
                continue

            stock = stock_map.get(sym)
            if not stock:
                continue

            msg = format_alert(stock, {sym: pd}, nifty_chg)
            print(f"[dip_monitor] DIP DETECTED: {sym} {pd['chg_pct']}% — sending alert")

            if dm["delivery"]["whatsapp"]:
                send_whatsapp(msg)
            if dm["delivery"]["email"]:
                send_email(f"ERA Dip Alert — {sym} {pd['chg_pct']:.1f}%", f"<pre>{msg}</pre>")

            # Record alert time
            state[sym] = datetime.utcnow().isoformat()
            alerts_sent += 1

    save_state(state)
    print(f"[dip_monitor] Done — {alerts_sent} alert(s) sent")


if __name__ == "__main__":
    run()
