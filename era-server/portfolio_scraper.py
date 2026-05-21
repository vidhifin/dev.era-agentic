"""
ERA Portfolio Scraper
---------------------
Priority order per request:
  1. In-memory cache (24h TTL)
  2. Live scrape (Dataroma for Buffett | Screener.in for Indian investors)
  3. Individual static JSON  (knowledge/portfolios/{slug}.json)
  4. Master portfolio JSON   (knowledge/master_portfolios.json)  ← covers all 14 investors
"""

import json
import re
import time
import logging
from pathlib import Path
from typing import Optional

log = logging.getLogger("portfolio_scraper")

# ── Config ────────────────────────────────────────────────────────────────────
CACHE_TTL_HOURS = 24
_HERE       = Path(__file__).parent
_STATIC_DIR = _HERE / "knowledge" / "portfolios"
_CACHE_DIR  = _STATIC_DIR / "cache"
_CACHE_DIR.mkdir(parents=True, exist_ok=True)

_MEM_CACHE: dict = {}

_SCREENER_MAP = {
    "rakesh-jhunjhunwala": "Rakesh-Jhunjhunwala",
    "radhakishan-damani":  "Radhakishan-Shivkishan-Damani",
    "ashish-kacholia":     "Ashish-Kacholia",
    "vijay-kedia":         "Vijay-Kishanlal-Kedia",
    "dolly-khanna":        "Dolly-Khanna",
    "porinju-veliyath":    "Porinju-V-Veliyath",
    "saurabh-mukherjea":   "Saurabh-Mukherjea",
}


# ── Public entry point ────────────────────────────────────────────────────────
def get_portfolio(slug: str, force_refresh: bool = False) -> Optional[dict]:
    if not force_refresh:
        cached = _from_cache(slug)
        if cached:
            return cached

    live = _scrape(slug)
    if live:
        _write_cache(slug, live)
        return live

    static = _load_static(slug)
    if static:
        static["_source_type"] = "static"
        return static

    log.warning("[portfolio] no data for: %s", slug)
    return None


# ── Cache ─────────────────────────────────────────────────────────────────────
def _from_cache(slug: str) -> Optional[dict]:
    entry = _MEM_CACHE.get(slug)
    if entry and (time.time() - entry["fetched_at"]) < CACHE_TTL_HOURS * 3600:
        return entry["data"]
    path = _CACHE_DIR / f"{slug}.json"
    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if (time.time() - payload.get("_cached_at", 0)) / 3600 < CACHE_TTL_HOURS:
                _MEM_CACHE[slug] = {"data": payload, "fetched_at": time.time()}
                return payload
        except Exception:
            pass
    return None


def _write_cache(slug: str, data: dict):
    data["_cached_at"]   = time.time()
    data["_source_type"] = "live"
    _MEM_CACHE[slug] = {"data": data, "fetched_at": time.time()}
    try:
        (_CACHE_DIR / f"{slug}.json").write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except Exception as e:
        log.warning("[portfolio] cache write failed %s: %s", slug, e)


# ── Static fallback chain ─────────────────────────────────────────────────────
def _load_static(slug: str) -> Optional[dict]:
    """Individual JSON → master JSON fallback."""
    p = _STATIC_DIR / f"{slug}.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            log.error("[portfolio] static read error %s: %s", slug, e)
    return _load_master(slug)


def _load_master(slug: str) -> Optional[dict]:
    """Read from knowledge/master_portfolios.json and convert to portfolio schema."""
    master_path = _HERE / "knowledge" / "master_portfolios.json"
    if not master_path.exists():
        return None
    try:
        master = json.loads(master_path.read_text(encoding="utf-8"))
    except Exception as e:
        log.error("[portfolio] master JSON read error: %s", e)
        return None

    inv_id = slug.replace("-", "_")
    for cat in master.get("categories", []):
        for inv in cat.get("investors", []):
            if inv.get("id") == inv_id:
                return _convert_master(slug, inv)
    return None


def _convert_master(slug: str, inv: dict) -> dict:
    """Convert master_portfolios.json investor entry → standard portfolio schema."""
    is_india = inv.get("country", "US").lower() == "india"
    currency = "INR" if is_india else "USD"

    raw = (inv.get("holdings")
           or inv.get("known_holdings")
           or inv.get("notable_historical_holdings")
           or [])

    holdings = []
    for h in raw:
        alloc = float(h.get("weight_pct") or 0)
        holdings.append({
            "symbol":        h.get("ticker", ""),
            "company_name":  h.get("name", h.get("ticker", "")),
            "sector":        h.get("sector", ""),
            "allocation_pct": round(alloc, 1),
            "value_cr":      None,
            "change":        "unchanged",
            "conviction":    "high" if alloc > 10 else ("medium" if alloc > 3 else "low"),
            "stake_pct":     h.get("stake_pct"),
        })

    sector_map: dict = {}
    for h in holdings:
        if h["allocation_pct"] and h["sector"]:
            sector_map[h["sector"]] = sector_map.get(h["sector"], 0) + h["allocation_pct"]
    top_sectors = sorted(
        [{"name": k, "pct": round(v, 1)} for k, v in sector_map.items()],
        key=lambda x: -x["pct"]
    )[:7]

    key_moves = [
        f"{h.get('name', h.get('ticker',''))}: {h['note']}"
        for h in raw if h.get("note")
    ]
    if not key_moves and inv.get("investment_philosophy"):
        key_moves = [inv["investment_philosophy"][:160] + "…"]

    return {
        "investor_slug": slug,
        "investor_name": inv.get("name", ""),
        "entity":        inv.get("firm", ""),
        "as_of":         inv.get("last_updated", "Latest"),
        "source":        inv.get("data_source", ""),
        "source_url":    "",
        "market":        "IN" if is_india else "US",
        "currency":      currency,
        "data_note":     inv.get("portfolio_note", ""),
        "holdings":      holdings,
        "top_sectors":   top_sectors,
        "key_moves":     key_moves,
        "_source_type":  "static",
    }


# ── Scraping dispatch ─────────────────────────────────────────────────────────
def _scrape(slug: str) -> Optional[dict]:
    try:
        if slug == "warren-buffett":
            return _scrape_buffett_dataroma()
        if slug in _SCREENER_MAP:
            return _scrape_screener(slug, _SCREENER_MAP[slug])
    except Exception as e:
        log.warning("[portfolio] scrape failed %s: %s", slug, e)
    return None


# ── Buffett — Dataroma ────────────────────────────────────────────────────────
def _scrape_buffett_dataroma() -> Optional[dict]:
    try:
        import urllib.request
        req = urllib.request.Request(
            "https://www.dataroma.com/m/holdings.php?m=BRK",
            headers={"User-Agent": "Mozilla/5.0 (compatible; ERA-Research/1.0)"}
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            html = r.read().decode("utf-8", errors="replace")
        return _parse_dataroma_html(html)
    except Exception as e:
        log.warning("[portfolio] Dataroma failed: %s", e)
        return None


def _parse_dataroma_html(html: str) -> Optional[dict]:
    try:
        from html.parser import HTMLParser

        class P(HTMLParser):
            def __init__(self):
                super().__init__()
                self.in_t = self.in_r = self.in_c = False
                self.rows, self.cur, self.buf = [], [], ""
            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                if tag == "table" and "holdings" in d.get("id", ""):
                    self.in_t = True
                if self.in_t and tag == "tr":
                    self.in_r = True; self.cur = []
                if self.in_r and tag in ("td", "th"):
                    self.in_c = True; self.buf = ""
            def handle_endtag(self, tag):
                if tag == "table": self.in_t = False
                if self.in_t and tag == "tr":
                    if self.cur: self.rows.append(self.cur)
                    self.in_r = False
                if self.in_r and tag in ("td", "th"):
                    self.cur.append(self.buf.strip()); self.in_c = False
            def handle_data(self, data):
                if self.in_c: self.buf += data

        p = P(); p.feed(html)
        holdings = []
        for row in p.rows[1:]:
            if len(row) < 3: continue
            try:
                pct = float(row[2].replace("%", "").replace(",", "").strip())
            except ValueError:
                continue
            holdings.append({
                "symbol":        row[0].strip(),
                "company_name":  row[1].strip() if len(row) > 1 else "",
                "sector":        row[4].strip() if len(row) > 4 else "—",
                "allocation_pct": round(pct, 2),
                "value_cr":      None,
                "change":        "unchanged",
                "conviction":    "high" if pct > 5 else ("medium" if pct > 1 else "low"),
                "stake_pct":     None,
            })

        if not holdings:
            return None

        sector_map: dict = {}
        for h in holdings:
            s = h["sector"] or "Other"
            sector_map[s] = sector_map.get(s, 0) + h["allocation_pct"]

        return {
            "investor_slug": "warren-buffett",
            "investor_name": "Warren Buffett",
            "entity":        "Berkshire Hathaway Inc.",
            "as_of":         "Latest (Dataroma)",
            "source":        "Dataroma — SEC 13F",
            "source_url":    "https://www.dataroma.com/m/holdings.php?m=BRK",
            "market":        "US",
            "currency":      "USD",
            "data_note":     "Live data from Dataroma (SEC 13F). Updated quarterly.",
            "holdings":      holdings[:15],
            "top_sectors":   sorted(
                [{"name": k, "pct": round(v, 1)} for k, v in sector_map.items()],
                key=lambda x: -x["pct"]
            )[:8],
            "key_moves":     [],
            "_source_type":  "live",
        }
    except Exception as e:
        log.warning("[portfolio] Dataroma parse error: %s", e)
        return None


# ── Indian investors — Screener.in ────────────────────────────────────────────
def _scrape_screener(slug: str, screener_name: str) -> Optional[dict]:
    try:
        import urllib.request
        url = f"https://www.screener.in/investor/{screener_name}/"
        req = urllib.request.Request(url, headers={
            "User-Agent":    "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Accept":        "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
        })
        with urllib.request.urlopen(req, timeout=12) as r:
            html = r.read().decode("utf-8", errors="replace")
        parsed = _parse_screener_html(slug, html)
        if parsed and len(parsed.get("holdings", [])) >= 3:
            return parsed
    except Exception as e:
        log.warning("[portfolio] Screener.in failed for %s: %s", slug, e)
    return None


def _parse_screener_html(slug: str, html: str) -> Optional[dict]:
    try:
        from html.parser import HTMLParser

        class SP(HTMLParser):
            def __init__(self):
                super().__init__()
                self.holdings = []
                self.in_table = self.in_row = self.in_cell = False
                self.cells, self.buf = [], ""
            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                if tag == "table" and "portfolio" in d.get("class", "").lower():
                    self.in_table = True
                if self.in_table and tag == "tr":
                    self.in_row = True; self.cells = []
                if self.in_row and tag in ("td", "th"):
                    self.in_cell = True; self.buf = ""
            def handle_endtag(self, tag):
                if tag == "table": self.in_table = False
                if self.in_table and tag == "tr" and self.in_row:
                    if len(self.cells) >= 3: self.holdings.append(list(self.cells))
                    self.in_row = False
                if self.in_row and tag in ("td", "th"):
                    self.cells.append(self.buf.strip()); self.in_cell = False
            def handle_data(self, data):
                if self.in_cell: self.buf += data.strip() + " "

        sp = SP(); sp.feed(html)
        static = _load_static(slug) or {}
        static_map = {h["symbol"]: h for h in static.get("holdings", [])}

        holdings_out, total_cr = [], 0.0
        for row in sp.holdings:
            if not row or len(row) < 3: continue
            name = row[0].strip()
            if not name or name.lower() in ("company", "name", ""): continue
            try:
                val_cr = float(re.sub(r"[^\d.]", "", row[1])) if row[1].strip() else 0.0
            except ValueError:
                val_cr = 0.0
            try:
                pct = float(re.sub(r"[^\d.]", "", row[2])) if row[2].strip() else 0.0
            except ValueError:
                pct = 0.0

            sym = name.upper().replace(" ", "")
            sh  = static_map.get(sym, {})
            holdings_out.append({
                "symbol":        sym,
                "company_name":  name,
                "sector":        sh.get("sector", "—"),
                "allocation_pct": round(pct, 2),
                "value_cr":      round(val_cr, 0),
                "change":        sh.get("change", "unchanged"),
                "conviction":    "high" if pct > 10 else ("medium" if pct > 3 else "low"),
                "stake_pct":     sh.get("stake_pct"),
            })
            total_cr += val_cr

        if not holdings_out:
            return None

        holdings_out.sort(key=lambda h: -h["allocation_pct"])
        return {
            **static,
            "as_of":           "Latest (Screener.in)",
            "source":          "Screener.in (BSE Disclosures)",
            "total_value_cr":  round(total_cr, 0) or static.get("total_value_cr"),
            "holdings_count":  len(holdings_out),
            "holdings":        holdings_out[:15],
            "data_note":       "Live from Screener.in — updated after quarterly BSE disclosures.",
            "_source_type":    "live",
        }
    except Exception as e:
        log.warning("[portfolio] Screener parse error %s: %s", slug, e)
        return None


# ── DuckDB price enrichment ───────────────────────────────────────────────────
def enrich_with_prices(portfolio: dict) -> dict:
    """Add live prices for Indian holdings from DuckDB. Safe no-op if DB unavailable."""
    if not portfolio or portfolio.get("market") != "IN":
        return portfolio
    try:
        from db_connection import get_db, db_available
        if not db_available():
            return portfolio
        symbols = [
            h["symbol"] for h in portfolio.get("holdings", [])
            if h.get("symbol") and h["symbol"] not in ("OTHER", "—")
        ]
        if not symbols:
            return portfolio
        conn = get_db()
        placeholders = ",".join("?" * len(symbols))
        rows = conn.execute(
            f"SELECT symbol, close FROM prices WHERE symbol IN ({placeholders}) "
            f"ORDER BY date DESC LIMIT {len(symbols) * 2}",
            symbols
        ).fetchall()
        price_map = {}
        for sym, price in rows:
            if sym not in price_map:
                price_map[sym] = price
        for h in portfolio.get("holdings", []):
            if h.get("symbol") in price_map:
                h["current_price"] = price_map[h["symbol"]]
    except Exception as e:
        log.debug("[portfolio] price enrichment skipped: %s", e)
    return portfolio
