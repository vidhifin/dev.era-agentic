"""
ERA Options Screener — /api/options/*
NSE F&O options chain data: chain view, PCR, max pain, ATM IV.
Uses NSE's public option-chain API with browser-like session warm-up.
Data is cached 3 min (NSE refreshes every ~3 min during market hours).
"""

import time
import threading
from typing import Optional

import requests
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

router = APIRouter()

_NSE_BASE = "https://www.nseindia.com"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer": "https://www.nseindia.com/option-chain",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}

_INDEX_SYMBOLS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "NIFTYIT"}

_TOP_FO_STOCKS = [
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "BAJFINANCE",
    "HCLTECH", "WIPRO", "AXISBANK", "KOTAKBANK", "LT", "TATAMOTORS", "MARUTI",
    "SUNPHARMA", "TITAN", "ADANIENT", "M&M", "ONGC", "NTPC", "POWERGRID",
    "JSWSTEEL", "TATASTEEL", "COALINDIA", "HINDALCO", "DRREDDY", "DIVISLAB",
    "CIPLA", "APOLLOHOSP", "BAJAJFINSV", "NESTLEIND", "BRITANNIA", "ITC",
    "HINDUNILVR", "EICHERMOT", "HEROMOTOCO", "BAJAJ-AUTO", "TVSMOTO",
    "INDUSINDBK", "BANDHANBNK", "PNB", "BANKBARODA", "SIEMENS", "BEL", "HAL",
    "DMART", "ZOMATO", "ADANIPORTS", "BPCL", "GRASIM", "ULTRACEMCO",
]


# ── Thread-safe NSE HTTP client ───────────────────────────────────────────────

class _NSEClient:
    """Maintains a browser-like session so NSE API calls succeed."""

    _TTL = 240  # seconds before session is re-warmed

    def __init__(self):
        self._lock = threading.Lock()
        self._sess: Optional[requests.Session] = None
        self._born: float = 0.0

    def _warm(self) -> requests.Session:
        s = requests.Session()
        s.headers.update(_HEADERS)
        try:
            s.get(_NSE_BASE, timeout=8)
            time.sleep(0.5)
            s.get(f"{_NSE_BASE}/option-chain", timeout=8)
            time.sleep(0.3)
        except Exception:
            pass
        return s

    def get(self, path: str, params: Optional[dict] = None) -> Optional[dict]:
        url = f"{_NSE_BASE}{path}"
        for attempt in range(2):
            with self._lock:
                if self._sess is None or (time.time() - self._born) > self._TTL:
                    self._sess = self._warm()
                    self._born = time.time()
                sess = self._sess
            try:
                r = sess.get(url, params=params, timeout=14)
                if r.status_code in (401, 403):
                    with self._lock:
                        self._sess = None
                    if attempt == 0:
                        continue
                    return None
                r.raise_for_status()
                return r.json()
            except Exception as e:
                print(f"[options] NSE {url}: {e!r}", flush=True)
                with self._lock:
                    self._sess = None
                if attempt == 1:
                    return None
        return None


_nse = _NSEClient()


# ── In-process response cache ─────────────────────────────────────────────────

_CACHE: dict[str, tuple[float, dict]] = {}
_CHAIN_TTL = 180  # 3 min


def _cached(key: str, ttl: int, fetcher) -> Optional[dict]:
    entry = _CACHE.get(key)
    if entry and (time.time() - entry[0]) < ttl:
        return entry[1]
    fresh = fetcher()
    if fresh is not None:
        _CACHE[key] = (time.time(), fresh)
        return fresh
    return entry[1] if entry else None


# ── Data processing ────────────────────────────────────────────────────────────

def _max_pain(records: list) -> Optional[float]:
    """
    Strike price where total payout to option buyers is minimised
    (i.e. writers' max profit point).
    """
    oi: dict[float, tuple[float, float]] = {}
    for r in records:
        sp = r.get("strikePrice")
        if sp is None:
            continue
        ce_oi = float((r.get("CE") or {}).get("openInterest") or 0)
        pe_oi = float((r.get("PE") or {}).get("openInterest") or 0)
        oi[float(sp)] = (ce_oi, pe_oi)
    if not oi:
        return None
    best_strike, best_pain = None, float("inf")
    for test in oi:
        pain = sum(
            max(0.0, test - sp) * ce + max(0.0, sp - test) * pe
            for sp, (ce, pe) in oi.items()
        )
        if pain < best_pain:
            best_pain, best_strike = pain, test
    return best_strike


def _process_chain(symbol: str, raw: dict) -> dict:
    rec = raw.get("records", {})
    expiry_dates: list[str] = rec.get("expiryDates", [])
    underlying: Optional[float] = rec.get("underlyingValue")
    timestamp: str = rec.get("timestamp", "")
    all_records: list = rec.get("data", [])

    by_exp: dict[str, list] = {}
    for r in all_records:
        by_exp.setdefault(r.get("expiryDate", ""), []).append(r)

    expiry_data: dict[str, dict] = {}
    for exp, recs in by_exp.items():
        rows = []
        tot_ce_oi = tot_pe_oi = 0
        max_ce_oi = max_pe_oi = 1  # avoid div-zero for heatmap

        for r in sorted(recs, key=lambda x: x.get("strikePrice", 0)):
            sp = r.get("strikePrice")
            ce = r.get("CE") or {}
            pe = r.get("PE") or {}
            ce_oi = int(ce.get("openInterest") or 0)
            pe_oi = int(pe.get("openInterest") or 0)
            tot_ce_oi += ce_oi
            tot_pe_oi += pe_oi
            max_ce_oi = max(max_ce_oi, ce_oi)
            max_pe_oi = max(max_pe_oi, pe_oi)
            rows.append({
                "strike": sp,
                "ce_oi":    ce_oi,
                "ce_oi_chg": int(ce.get("changeinOpenInterest") or 0),
                "ce_iv":    round(float(ce.get("impliedVolatility") or 0), 2),
                "ce_ltp":   round(float(ce.get("lastPrice") or 0), 2),
                "ce_vol":   int(ce.get("totalTradedVolume") or 0),
                "ce_pchg":  round(float(ce.get("pChange") or 0), 2),
                "pe_oi":    pe_oi,
                "pe_oi_chg": int(pe.get("changeinOpenInterest") or 0),
                "pe_iv":    round(float(pe.get("impliedVolatility") or 0), 2),
                "pe_ltp":   round(float(pe.get("lastPrice") or 0), 2),
                "pe_vol":   int(pe.get("totalTradedVolume") or 0),
                "pe_pchg":  round(float(pe.get("pChange") or 0), 2),
            })

        pcr = round(tot_pe_oi / tot_ce_oi, 3) if tot_ce_oi > 0 else None
        mp = _max_pain(recs)

        atm_iv = None
        if underlying and rows:
            nearest = min(rows, key=lambda x: abs((x["strike"] or 0) - underlying))
            c, p = nearest["ce_iv"], nearest["pe_iv"]
            atm_iv = round((c + p) / 2, 2) if c and p else (c or p or None)

        expiry_data[exp] = {
            "rows": rows,
            "total_ce_oi": tot_ce_oi,
            "total_pe_oi": tot_pe_oi,
            "max_ce_oi": max_ce_oi,
            "max_pe_oi": max_pe_oi,
            "pcr": pcr,
            "max_pain": mp,
            "atm_iv": atm_iv,
        }

    return {
        "symbol": symbol,
        "underlying": underlying,
        "timestamp": timestamp,
        "expiry_dates": expiry_dates,
        "expiry_data": expiry_data,
    }


def _fetch_raw(symbol: str) -> Optional[dict]:
    if symbol in _INDEX_SYMBOLS:
        return _nse.get("/api/option-chain-indices", {"symbol": symbol})
    return _nse.get("/api/option-chain-equities", {"symbol": symbol})


# ── API routes ─────────────────────────────────────────────────────────────────

@router.get("/api/options/symbols")
async def get_fo_symbols():
    """Return index and top F&O stock symbols."""
    return {
        "indices": sorted(_INDEX_SYMBOLS),
        "stocks":  _TOP_FO_STOCKS,
    }


@router.get("/api/options/chain")
async def get_options_chain(
    symbol: str = Query("NIFTY"),
    expiry: Optional[str] = Query(None),
):
    """
    Full options chain for one symbol.
    Returns: underlying, expiry_dates[], selected expiry chain (rows + stats).
    """
    sym = symbol.upper().strip()
    cache_key = f"chain:{sym}"
    raw = _cached(cache_key, _CHAIN_TTL, lambda: _fetch_raw(sym))

    if raw is None:
        return JSONResponse(
            {
                "error": (
                    f"Options data unavailable for {sym}. "
                    "NSE may be closed, the symbol may not be F&O eligible, "
                    "or the service is temporarily down. Try again in a moment."
                )
            },
            status_code=503,
        )

    processed = _process_chain(sym, raw)
    target_exp = (
        expiry if (expiry and expiry in processed["expiry_data"])
        else (processed["expiry_dates"][0] if processed["expiry_dates"] else None)
    )

    return {
        "symbol":       sym,
        "underlying":   processed["underlying"],
        "timestamp":    processed["timestamp"],
        "expiry_dates": processed["expiry_dates"],
        "expiry":       target_exp,
        "chain":        processed["expiry_data"].get(target_exp) or {},
    }


@router.get("/api/options/summary")
async def get_options_summary():
    """
    Quick overview for key indices: underlying, PCR, max pain, ATM IV.
    Used by the screener dashboard cards.
    """
    WATCH = ["NIFTY", "BANKNIFTY", "FINNIFTY"]
    results = []
    for sym in WATCH:
        cache_key = f"chain:{sym}"
        raw = _cached(cache_key, _CHAIN_TTL, lambda s=sym: _fetch_raw(s))
        if raw is None:
            results.append({"symbol": sym, "error": "unavailable"})
            continue
        proc = _process_chain(sym, raw)
        first = proc["expiry_dates"][0] if proc["expiry_dates"] else None
        exp_d = proc["expiry_data"].get(first, {}) if first else {}
        results.append({
            "symbol":    sym,
            "underlying": proc["underlying"],
            "expiry":    first,
            "pcr":       exp_d.get("pcr"),
            "max_pain":  exp_d.get("max_pain"),
            "atm_iv":    exp_d.get("atm_iv"),
            "total_ce_oi": exp_d.get("total_ce_oi"),
            "total_pe_oi": exp_d.get("total_pe_oi"),
        })
    return {"data": results}
