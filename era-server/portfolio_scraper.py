"""
ERA Portfolio Scraper
---------------------
Priority order per request:
  1. In-memory cache (24h TTL)
  2. Live scrape:
       - SEC EDGAR 13F-HR  →  US institutional investors (Buffett, Munger)
       - Screener.in        →  Indian investors
  3. Individual static JSON  (knowledge/portfolios/{slug}.json)
  4. Master portfolio JSON   (knowledge/master_portfolios.json)
"""

import json
import re
import time
import logging
from datetime import datetime, timedelta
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

# ── Trendlyne mapping  (slug → Trendlyne investor URL slug) ──────────────────
_TRENDLYNE_MAP = {
    "rakesh-jhunjhunwala": "53781/latest/rakesh-jhunjhunwala-and-associates-portfolio",
    "radhakishan-damani":  "178317/latest/radhakishan-damani-portfolio",
    "ashish-kacholia":     "53746/latest/ashish-kacholia-portfolio",
    "vijay-kedia":         "53805/latest/vijay-kishanlal-kedia-portfolio",
    "dolly-khanna":        "53757/latest/dolly-khanna-portfolio",
    "porinju-veliyath":    "53777/latest/porinju-v-veliyath-portfolio",
    "shivani-trivedi":     "53798/latest/shivani-tejas-trivedi-portfolio",
}

# ── Screener.in mapping  (slug → Screener investor URL slug) — fallback ───────
_SCREENER_MAP = {
    "rakesh-jhunjhunwala": "Rakesh-Jhunjhunwala",
    "radhakishan-damani":  "Radhakishan-Shivkishan-Damani",
    "ashish-kacholia":     "Ashish-Kacholia",
    "vijay-kedia":         "Vijay-Kishanlal-Kedia",
    "dolly-khanna":        "Dolly-Khanna",
    "porinju-veliyath":    "Porinju-V-Veliyath",
    "shivani-trivedi":     "Shivani-Tejas-Trivedi",
}


# ── Public entry point ────────────────────────────────────────────────────────
def get_portfolio(slug: str, force_refresh: bool = False) -> Optional[dict]:
    if not force_refresh:
        cached = _from_cache(slug)
        if cached:
            return cached

        # If static JSON was manually refreshed within 90 days, use it directly.
        # This prevents the live scraper from overwriting good hand-curated data
        # with bad Screener.in entity-table results.
        static = _load_static(slug)
        if static and static.get("_refreshed_at"):
            try:
                from datetime import datetime, timezone
                refreshed = datetime.fromisoformat(
                    static["_refreshed_at"].replace("Z", "+00:00")
                )
                age_days = (datetime.now(timezone.utc) - refreshed).days
                if age_days < 90:
                    log.debug("[portfolio] static JSON fresh (%d days) for %s — skipping live scrape", age_days, slug)
                    return static
            except Exception:
                pass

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


# ── Investor metadata loader ──────────────────────────────────────────────────
def _get_investor_meta(slug: str) -> Optional[dict]:
    """
    Read investors.json and return the entry for this slug.
    Called at scrape-time so any new investor added to investors.json
    is automatically picked up — no code changes needed.
    """
    inv_path = _HERE / "knowledge" / "investors.json"
    try:
        investors = json.loads(inv_path.read_text(encoding="utf-8"))
        return next((i for i in investors if i.get("slug") == slug), None)
    except Exception as e:
        log.warning("[portfolio] could not load investors.json: %s", e)
        return None


# ── Scraping dispatch ─────────────────────────────────────────────────────────
def _scrape(slug: str) -> Optional[dict]:
    """
    Routing logic:
      • Global investor with edgar_cik in investors.json  → SEC EDGAR 13F
      • Indian investor in _TRENDLYNE_MAP                 → Trendlyne (primary)
        if Trendlyne fails                                → Screener.in (fallback)
      • Anything else                                      → None (falls to static)

    To add a new global investor: set edgar_cik + edgar_entity in investors.json.
    To add a new Indian investor: add slug to both _TRENDLYNE_MAP and _SCREENER_MAP.
    No changes to this function needed.
    """
    try:
        meta = _get_investor_meta(slug)

        # ── Global: EDGAR 13F ─────────────────────────────────────────────────
        if meta and meta.get("edgar_cik"):
            edgar_meta = {
                "cik":    meta["edgar_cik"],
                "name":   meta["name"],
                "entity": meta.get("edgar_entity", meta["name"]),
            }
            return _scrape_edgar_13f(slug, edgar_meta)

        # ── Indian: Trendlyne (primary) → Screener.in (fallback) ─────────────
        if slug in _TRENDLYNE_MAP:
            result = _scrape_trendlyne(slug, _TRENDLYNE_MAP[slug])
            if result and len(result.get("holdings", [])) >= 3:
                return result
            log.warning("[portfolio] Trendlyne returned thin data for %s, trying Screener.in", slug)

        if slug in _SCREENER_MAP:
            return _scrape_screener(slug, _SCREENER_MAP[slug])

    except Exception as e:
        log.warning("[portfolio] scrape failed %s: %s", slug, e)
    return None


# ── SEC EDGAR 13F — all global investors ─────────────────────────────────────
def _scrape_edgar_13f(slug: str, meta: dict) -> Optional[dict]:
    """
    Fetch the latest 13F-HR filing from SEC EDGAR.
    Steps:
      1. GET submissions JSON → find latest 13F-HR accession + date
      2. Locate the infotable XML via index.json, then index.htm as fallback
      3. Fetch and parse the XML (generous timeout for large funds)
    """
    import urllib.request

    cik    = meta["cik"]
    cik10  = cik.zfill(10)
    ua     = {"User-Agent": "ERA-Research info@era-research.com"}

    # ── 1. Submissions JSON ───────────────────────────────────────────────────
    subs_url = f"https://data.sec.gov/submissions/CIK{cik10}.json"
    req = urllib.request.Request(subs_url, headers={**ua, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        subs = json.loads(r.read().decode("utf-8"))

    recent  = subs.get("filings", {}).get("recent", {})
    forms   = recent.get("form", [])
    acc_nos = recent.get("accessionNumber", [])
    dates   = recent.get("filingDate", [])
    pdocs   = recent.get("primaryDocument", [])
    pdescs  = recent.get("primaryDocDescription", [])

    # Most recent 13F-HR (EDGAR returns newest first)
    idx = next((i for i, f in enumerate(forms) if f == "13F-HR"), None)
    if idx is None:
        log.warning("[EDGAR] no 13F-HR found for CIK %s (%s)", cik, meta.get("name"))
        return None

    accession   = acc_nos[idx]               # "0001067983-25-000009"
    filing_date = dates[idx]                 # "2025-02-14"
    acc_nodash  = accession.replace("-", "")
    primary_doc = pdocs[idx]  if idx < len(pdocs)  else ""
    primary_desc = pdescs[idx] if idx < len(pdescs) else ""

    # Quarter label
    filing_dt = datetime.strptime(filing_date, "%Y-%m-%d")
    report_dt = filing_dt - timedelta(days=45)
    quarter   = (report_dt.month - 1) // 3 + 1
    as_of     = f"{report_dt.year}-Q{quarter}"

    # ── 2. Locate the infotable XML ───────────────────────────────────────────
    xml_filename = _edgar_find_infotable(
        cik, acc_nodash, accession, primary_doc, primary_desc, ua
    )
    if not xml_filename:
        log.warning("[EDGAR] infotable XML not found for %s / %s", meta.get("name"), accession)
        return None

    # ── 3. Fetch XML (large timeout — Gotham has 1700+ positions) ────────────
    xml_url = (
        f"https://www.sec.gov/Archives/edgar/data/{cik}"
        f"/{acc_nodash}/{xml_filename}"
    )
    req3 = urllib.request.Request(xml_url, headers={**ua, "Accept": "application/xml"})
    with urllib.request.urlopen(req3, timeout=60) as r:
        xml_raw = r.read().decode("utf-8", errors="replace")

    return _parse_13f_xml(slug, meta, xml_raw, as_of, filing_date, accession, cik)


def _edgar_find_infotable(
    cik: str,
    acc_nodash: str,
    accession: str,
    primary_doc: str,
    primary_desc: str,
    ua: dict,
) -> Optional[str]:
    """
    Return the filename of the 13F information-table XML within the filing.
    Tries three methods in order:
      A. primaryDocument is already the infotable (some small filers)
      B. Parse index.json (modern EDGAR)
      C. Parse index.htm (universal fallback)
    """
    import urllib.request

    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}"

    # ── A. Primary document might be the infotable directly ──────────────────
    if primary_doc and primary_doc.lower().endswith(".xml"):
        desc_low = primary_desc.lower()
        if any(k in desc_low for k in ("information table", "infotable", "holdings")):
            return primary_doc
        name_low = primary_doc.lower()
        if any(k in name_low for k in ("infotable", "holdings")):
            return primary_doc

    # ── B. index.json ─────────────────────────────────────────────────────────
    try:
        req = urllib.request.Request(
            f"{base}/index.json",
            headers={**ua, "Accept": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            idx = json.loads(r.read().decode("utf-8"))

        items = idx.get("directory", {}).get("item", [])
        # Priority: filename contains infotable/holdings
        for item in items:
            name = item.get("name", "")
            if name.lower().endswith(".xml") and any(
                k in name.lower() for k in ("infotable", "holdings")
            ):
                log.debug("[EDGAR] index.json found infotable: %s", name)
                return name
        # Fallback: any XML that isn't obviously the cover
        for item in items:
            name = item.get("name", "")
            if name.lower().endswith(".xml") and not any(
                k in name.lower() for k in ("cover", "submission", "primary_doc")
            ):
                log.debug("[EDGAR] index.json fallback XML: %s", name)
                return name
    except Exception as e:
        log.debug("[EDGAR] index.json failed (%s): %s", cik, e)

    # ── C. index.htm ──────────────────────────────────────────────────────────
    try:
        req = urllib.request.Request(
            f"{base}/{accession}-index.htm",
            headers=ua
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            html = r.read().decode("utf-8", errors="replace")

        # Look for XML link preceded by "INFORMATION TABLE" description
        m = re.search(
            r'INFORMATION[^\n]*TABLE[^\n]*\n[^\n]*href="([^"]+\.xml)"',
            html, re.IGNORECASE
        )
        if m:
            name = m.group(1).split("/")[-1]
            log.debug("[EDGAR] index.htm found infotable via description: %s", name)
            return name

        # Any XML href that contains infotable/holdings in its path
        for link in re.findall(r'href="([^"]+\.xml)"', html):
            name = link.split("/")[-1]
            if any(k in name.lower() for k in ("infotable", "holdings")):
                log.debug("[EDGAR] index.htm found infotable via filename: %s", name)
                return name

        # Last resort: first XML that isn't the cover
        for link in re.findall(r'href="([^"]+\.xml)"', html):
            name = link.split("/")[-1]
            if not any(k in name.lower() for k in ("cover", "submission")):
                log.debug("[EDGAR] index.htm fallback XML: %s", name)
                return name
    except Exception as e:
        log.debug("[EDGAR] index.htm failed (%s): %s", cik, e)

    return None


def _parse_13f_xml(
    slug: str,
    meta: dict,
    xml_raw: str,
    as_of: str,
    filing_date: str,
    accession: str,
    cik: str,
) -> Optional[dict]:
    """Parse SEC 13F information-table XML into the standard portfolio schema."""
    import xml.etree.ElementTree as ET

    # Strip XML namespaces so ElementTree can find tags without prefix
    xml_clean = re.sub(r'\s+xmlns(?::\w+)?="[^"]*"', "", xml_raw)
    xml_clean = re.sub(r"<(\w+):(\w+)", r"<\2", xml_clean)
    xml_clean = re.sub(r"</(\w+):(\w+)", r"</\2", xml_clean)

    try:
        root = ET.fromstring(xml_clean)
    except ET.ParseError as e:
        log.warning("[EDGAR] XML parse error: %s", e)
        return None

    holdings_raw = []
    for info in root.iter("infoTable"):
        name_el  = info.find("nameOfIssuer")
        val_el   = info.find("value")

        if name_el is None or val_el is None:
            continue

        name = (name_el.text or "").strip()
        try:
            value_k = int(str(val_el.text).replace(",", "").strip())
        except (ValueError, AttributeError):
            continue

        if not name or value_k <= 0:
            continue

        holdings_raw.append({"name": name, "value_k_usd": value_k})

    if not holdings_raw:
        log.warning("[EDGAR] no holdings parsed from XML for %s", slug)
        return None

    # Sort by value descending, compute allocation %
    holdings_raw.sort(key=lambda x: -x["value_k_usd"])
    total_k = sum(h["value_k_usd"] for h in holdings_raw)

    holdings = []
    for h in holdings_raw[:20]:
        alloc = round(h["value_k_usd"] / total_k * 100, 2) if total_k > 0 else 0
        display_name = h["name"].title()
        holdings.append({
            "symbol":         display_name.split()[0][:8],   # rough ticker proxy
            "company_name":   display_name,
            "sector":         "—",
            "allocation_pct": alloc,
            "value_cr":       None,
            "change":         "unchanged",
            "conviction":     "high" if alloc > 5 else ("medium" if alloc > 1 else "low"),
            "stake_pct":      None,
        })

    total_usd_bn = round(total_k / 1_000_000, 2)   # billions

    return {
        "investor_slug": slug,
        "investor_name": meta["name"],
        "entity":        meta["entity"],
        "as_of":         as_of,
        "source":        "SEC EDGAR 13F-HR",
        "source_url":    (
            f"https://www.sec.gov/cgi-bin/browse-edgar"
            f"?action=getcompany&CIK={cik}&type=13F-HR&dateb=&owner=include&count=10"
        ),
        "market":        "US",
        "currency":      "USD",
        "data_note":     (
            f"Filed {filing_date} · Accession {accession} · "
            f"Portfolio value ~${total_usd_bn}B · "
            "13F reports US-listed equity positions. Updated quarterly."
        ),
        "holdings":      holdings,
        "top_sectors":   [],
        "key_moves":     [],
        "_source_type":  "live",
    }


# ── Indian investors — Trendlyne (primary) ────────────────────────────────────
def _scrape_trendlyne(slug: str, trendlyne_slug: str) -> Optional[dict]:
    """
    Fetch investor portfolio from Trendlyne.
    URL: https://trendlyne.com/investors/{trendlyne_slug}/portfolio/

    Trendlyne portfolio table columns (confirmed layout):
      Company | No. of Shares | Value (₹ Cr) | % of portfolio | Change | Stake %
    """
    import urllib.request
    from html.parser import HTMLParser

    url = f"https://trendlyne.com/portfolio/superstar-shareholders/{trendlyne_slug}/"
    headers = {
        "User-Agent":      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept":          "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer":         "https://trendlyne.com/",
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as r:
            html = r.read().decode("utf-8", errors="replace")
    except Exception as e:
        log.warning("[portfolio] Trendlyne fetch failed for %s: %s", slug, e)
        return None

    return _parse_trendlyne_html(slug, trendlyne_slug, html)


def _parse_trendlyne_html(slug: str, trendlyne_slug: str, html: str) -> Optional[dict]:
    """
    Parse Trendlyne investor portfolio page HTML.
    Extracts all <table> elements and identifies the portfolio table by headers.
    """
    from html.parser import HTMLParser

    class TP(HTMLParser):
        def __init__(self):
            super().__init__()
            self.tables: list = []
            self._cur:   list = None
            self._row:   list = None
            self._buf:   str  = ""
            self._in_cell = False

        def handle_starttag(self, tag, attrs):
            if tag == "table":
                self._cur = []
            if self._cur is not None:
                if tag == "tr":
                    self._row = []
                    self._buf = ""
                elif tag in ("td", "th") and self._row is not None:
                    self._in_cell = True
                    self._buf = ""

        def handle_endtag(self, tag):
            if tag == "table":
                if self._cur:
                    self.tables.append(self._cur)
                self._cur = None
                self._row = None
            if self._cur is not None:
                if tag == "tr" and self._row is not None:
                    if self._row:
                        self._cur.append(list(self._row))
                    self._row = None
                elif tag in ("td", "th") and self._row is not None:
                    self._row.append(self._buf.strip())
                    self._in_cell = False

        def handle_data(self, data):
            if self._in_cell:
                self._buf += data

    tp = TP()
    tp.feed(html)

    # ── Find the portfolio table by header keywords ───────────────────────────
    KEYWORDS = {"company", "portfolio", "value", "shares", "stake", "holding"}
    portfolio_table = None
    name_col = pct_col = val_col = change_col = stake_col = -1

    for table in tp.tables:
        if not table or len(table) < 3:
            continue
        header = [c.lower().strip() for c in table[0]]
        header_text = " ".join(header)
        if sum(1 for kw in KEYWORDS if kw in header_text) < 2:
            continue

        for i, h in enumerate(header):
            if any(k in h for k in ("company", "name", "stock")):
                name_col = i
            elif "%" in h and any(k in h for k in ("portfolio", "holding", "allocation")):
                pct_col = i
            elif any(k in h for k in ("value", "₹", "amount", "worth")):
                val_col = i
            elif any(k in h for k in ("change", "activity", "trend")):
                change_col = i
            elif "stake" in h:
                stake_col = i

        if name_col < 0:
            name_col = 0  # assume first col is company name
        if len(table) > 2:
            portfolio_table = table
            break

    if not portfolio_table:
        log.warning("[trendlyne] no portfolio table found for %s", slug)
        return None

    # ── Load static data for sector enrichment ────────────────────────────────
    static     = _load_static(slug) or {}
    static_map = {h["symbol"]: h for h in static.get("holdings", [])}

    # ── Parse rows ────────────────────────────────────────────────────────────
    holdings_out: list = []
    total_cr = 0.0

    # Detect quarter label from page (look for "Q" pattern in HTML)
    quarter_label = "Latest (Trendlyne)"
    import re as _re
    m = _re.search(r"(Q[1-4]\s+(?:FY)?\d{2,4}|[A-Z][a-z]+\s+\d{4})", html)
    if m:
        quarter_label = m.group(1).strip()

    for row in portfolio_table[1:]:
        if not row:
            continue
        col_n = name_col if name_col < len(row) else 0
        name = row[col_n].strip()
        if not name or name.lower() in ("company", "name", "stock", ""):
            continue

        # Allocation %
        pct = 0.0
        if pct_col >= 0 and pct_col < len(row):
            try:
                pct = float(_re.sub(r"[^\d.]", "", row[pct_col]))
            except ValueError:
                pass

        # Value ₹ Cr
        val_cr = 0.0
        if val_col >= 0 and val_col < len(row):
            try:
                val_cr = float(_re.sub(r"[^\d.]", "", row[val_col]))
            except ValueError:
                pass

        # Change
        change = "unchanged"
        if change_col >= 0 and change_col < len(row):
            raw_ch = row[change_col].lower().strip()
            if any(k in raw_ch for k in ("increas", "added", "bought", "new")):
                change = "added"
            elif any(k in raw_ch for k in ("decreas", "reduc", "sold", "exit")):
                change = "reduced"
            elif "new" in raw_ch:
                change = "new"

        # Stake %
        stake = None
        if stake_col >= 0 and stake_col < len(row):
            try:
                stake = float(_re.sub(r"[^\d.]", "", row[stake_col]))
            except ValueError:
                pass

        sym = _re.sub(r"\s+", "", name.upper())[:12]
        sh  = static_map.get(sym, {})

        holdings_out.append({
            "symbol":         sym,
            "company_name":   name,
            "sector":         sh.get("sector", "—"),
            "allocation_pct": round(pct, 2),
            "value_cr":       round(val_cr, 0) if val_cr else None,
            "change":         change,
            "conviction":     "high" if pct > 10 else ("medium" if pct > 3 else "low"),
            "stake_pct":      stake if stake else sh.get("stake_pct"),
        })
        total_cr += val_cr

    if not holdings_out:
        log.warning("[trendlyne] zero holdings parsed for %s", slug)
        return None

    holdings_out.sort(key=lambda h: -h["allocation_pct"])

    # Build top_sectors
    sector_map: dict = {}
    for h in holdings_out:
        if h["allocation_pct"] and h["sector"] != "—":
            sector_map[h["sector"]] = sector_map.get(h["sector"], 0) + h["allocation_pct"]
    top_sectors = sorted(
        [{"name": k, "pct": round(v, 1)} for k, v in sector_map.items()],
        key=lambda x: -x["pct"]
    )[:7]

    return {
        **static,
        "as_of":          quarter_label,
        "source":         "Trendlyne (BSE Disclosures)",
        "source_url":     f"https://trendlyne.com/portfolio/superstar-shareholders/{trendlyne_slug}/",
        "total_value_cr": round(total_cr, 0) or static.get("total_value_cr"),
        "holdings_count": len(holdings_out),
        "holdings":       holdings_out[:15],
        "top_sectors":    top_sectors or static.get("top_sectors", []),
        "data_note":      "Live from Trendlyne — reflects latest quarterly BSE disclosures.",
        "_source_type":   "live",
    }


# ── Indian investors — Screener.in (fallback) ─────────────────────────────────
def _scrape_screener(slug: str, screener_name: str) -> Optional[dict]:
    import urllib.request
    url = f"https://www.screener.in/investor/{screener_name}/"
    req = urllib.request.Request(url, headers={
        "User-Agent":      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept":          "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer":         "https://www.screener.in/",
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            html = r.read().decode("utf-8", errors="replace")
        parsed = _parse_screener_html(slug, html)
        if parsed and len(parsed.get("holdings", [])) >= 3:
            return parsed
    except Exception as e:
        log.warning("[portfolio] Screener.in failed for %s: %s", slug, e)
    return None


def _parse_screener_html(slug: str, html: str) -> Optional[dict]:
    """
    Parse Screener.in investor portfolio page.

    Screener.in uses class="data-table" on portfolio tables, NOT class="portfolio".
    This parser collects ALL tables on the page and identifies the portfolio table
    by inspecting column headers — so it is resilient to class-name changes.
    """
    from html.parser import HTMLParser

    class SP(HTMLParser):
        def __init__(self):
            super().__init__()
            self.tables: list = []        # list of list-of-rows
            self._cur:   list = None      # current table rows
            self._row:   list = None      # current row cells
            self._buf:   str  = ""
            self._in_cell = False

        def handle_starttag(self, tag, attrs):
            if tag == "table":
                self._cur = []
            if self._cur is not None:
                if tag == "tr":
                    self._row = []
                    self._buf = ""
                elif tag in ("td", "th") and self._row is not None:
                    self._in_cell = True
                    self._buf = ""

        def handle_endtag(self, tag):
            if tag == "table":
                if self._cur:
                    self.tables.append(self._cur)
                self._cur = None
                self._row = None
            if self._cur is not None:
                if tag == "tr" and self._row is not None:
                    if self._row:
                        self._cur.append(list(self._row))
                    self._row = None
                elif tag in ("td", "th") and self._row is not None:
                    self._row.append(self._buf.strip())
                    self._in_cell = False

        def handle_data(self, data):
            if self._in_cell:
                self._buf += data

    sp = SP()
    sp.feed(html)

    # ── Find the portfolio table ──────────────────────────────────────────────
    # Screener.in portfolio table headers (any of these indicate the right table):
    PORTFOLIO_KEYWORDS = {"company", "value", "holding", "shares", "portfolio"}

    portfolio_table = None
    name_col = val_col = pct_col = -1

    for table in sp.tables:
        if not table or len(table) < 3:
            continue

        # Check first row for headers
        header = [c.lower().strip() for c in table[0]]
        header_text = " ".join(header)

        # Must match at least two portfolio-related keywords
        matched = sum(1 for kw in PORTFOLIO_KEYWORDS if kw in header_text)
        if matched < 2:
            continue

        # Identify column indices from headers
        _name = _val = _pct = -1
        for i, h in enumerate(header):
            if any(k in h for k in ("company", "name")):
                _name = i
            elif any(k in h for k in ("value", "₹", "amount", "worth")):
                _val = i
            elif "%" in h and any(k in h for k in ("holding", "portfolio", "allocation")):
                _pct = i

        # Need at least company column and some data
        if _name < 0 and len(header) > 0:
            _name = 0   # assume first col is company if nothing else matched

        if len(table) > 2:
            portfolio_table = table
            name_col, val_col, pct_col = _name, _val, _pct
            break

    if not portfolio_table:
        log.warning("[screener] no portfolio table found for %s", slug)
        return None

    # ── Load static data for sector / change enrichment ───────────────────────
    static     = _load_static(slug) or {}
    static_map = {h["symbol"]: h for h in static.get("holdings", [])}

    # ── Parse data rows ───────────────────────────────────────────────────────
    holdings_out: list = []
    total_cr = 0.0

    for row in portfolio_table[1:]:          # skip header row
        if not row:
            continue

        # Company name
        col_n = name_col if name_col >= 0 else 0
        if col_n >= len(row):
            continue
        name = row[col_n].strip()
        if not name or name.lower() in ("company", "name", ""):
            continue

        # Value (₹ Cr)
        val_cr = 0.0
        if val_col >= 0 and val_col < len(row) and row[val_col].strip():
            try:
                val_cr = float(re.sub(r"[^\d.]", "", row[val_col]))
            except ValueError:
                pass

        # Allocation %
        pct = 0.0
        if pct_col >= 0 and pct_col < len(row) and row[pct_col].strip():
            try:
                pct = float(re.sub(r"[^\d.]", "", row[pct_col]))
            except ValueError:
                pass

        # Normalise symbol for lookup
        sym = re.sub(r"\s+", "", name.upper())[:12]
        sh  = static_map.get(sym, {})

        holdings_out.append({
            "symbol":         sym,
            "company_name":   name,
            "sector":         sh.get("sector", "—"),
            "allocation_pct": round(pct, 2),
            "value_cr":       round(val_cr, 0),
            "change":         sh.get("change", "unchanged"),
            "conviction":     "high" if pct > 10 else ("medium" if pct > 3 else "low"),
            "stake_pct":      sh.get("stake_pct"),
        })
        total_cr += val_cr

    if not holdings_out:
        log.warning("[screener] zero holdings parsed for %s", slug)
        return None

    holdings_out.sort(key=lambda h: -h["allocation_pct"])

    return {
        **static,
        "as_of":          "Latest (Screener.in)",
        "source":         "Screener.in (BSE Disclosures)",
        "source_url":     f"https://www.screener.in/investor/{_SCREENER_MAP.get(slug, slug)}/",
        "total_value_cr": round(total_cr, 0) or static.get("total_value_cr"),
        "holdings_count": len(holdings_out),
        "holdings":       holdings_out[:15],
        "data_note":      "Live from Screener.in — reflects latest quarterly BSE disclosures.",
        "_source_type":   "live",
    }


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
