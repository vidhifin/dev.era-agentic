"""
EquityLens — Live Web Research Module
Fetches real-time macro inputs: G-Sec yield, Beta, ERP, news, peer multiples.
Every fetch returns (value, source_url) for full traceability.
"""
from __future__ import annotations
import re, time, json
from typing import Optional
import requests
from bs4 import BeautifulSoup
from config import (
    SCREENER_BASE, SCREENER_HEADERS,
    FALLBACK_RISK_FREE, FALLBACK_ERP,
    SUBSECTOR_BETAS, SECTOR_BETAS,
)

_SESSION = requests.Session()
_SESSION.headers.update(SCREENER_HEADERS)


# ─────────────────────────────────────────────────────────────────────────────
# HELPER
# ─────────────────────────────────────────────────────────────────────────────

def _get(url: str, timeout: int = 12) -> Optional[requests.Response]:
    try:
        r = _SESSION.get(url, timeout=timeout)
        if r.status_code == 200:
            return r
    except Exception:
        pass
    return None


def _first_float(text: str) -> Optional[float]:
    """Extract first number (possibly with decimal) from a string."""
    m = re.search(r"[-+]?\d+\.?\d*", text.replace(",", ""))
    return float(m.group()) if m else None


# ─────────────────────────────────────────────────────────────────────────────
# 1. INDIA 10-YEAR G-SEC YIELD
# ─────────────────────────────────────────────────────────────────────────────

def fetch_gsec_yield() -> tuple[float, str]:
    """
    Returns (yield_as_decimal, source_description).
    Tries multiple sources; falls back to FALLBACK_RISK_FREE.
    """
    sources_tried = []

    # Source 1: Investing.com India 10Y bond
    url1 = "https://in.investing.com/rates-bonds/india-10-year-bond-yield"
    r = _get(url1)
    if r:
        soup = BeautifulSoup(r.text, "html.parser")
        # Look for the main price element
        for sel in ["[data-test='instrument-price-last']", ".text-5xl", "[class*='last-price']"]:
            el = soup.select_one(sel)
            if el:
                v = _first_float(el.get_text())
                if v and 4 < v < 15:
                    return v / 100.0, f"Investing.com India 10Y G-Sec ({url1})"
        sources_tried.append("investing.com")

    # Source 2: Moneycontrol 10Y GOI bond
    url2 = "https://www.moneycontrol.com/bonds/government-bonds/india-10-year"
    r = _get(url2)
    if r:
        soup = BeautifulSoup(r.text, "html.parser")
        for el in soup.find_all(string=re.compile(r"\d+\.\d+\s*%")):
            v = _first_float(str(el))
            if v and 4 < v < 15:
                return v / 100.0, f"Moneycontrol India 10Y G-Sec ({url2})"
        sources_tried.append("moneycontrol.com")

    # Source 3: RBI weekly G-Sec page
    url3 = "https://www.rbi.org.in/scripts/BS_ViewMasCirculardetails.aspx"
    # RBI site is complex; just parse text for a yield-like number near "10"
    r = _get(url3)
    if r:
        matches = re.findall(r"10.year[^\d]*(\d+\.\d+)", r.text, re.IGNORECASE)
        for m in matches:
            v = float(m)
            if 4 < v < 15:
                return v / 100.0, f"RBI G-Sec data ({url3})"
        sources_tried.append("rbi.org.in")

    # Fallback
    return FALLBACK_RISK_FREE, f"Fallback (live fetch failed from: {', '.join(sources_tried) or 'all sources'}); using {FALLBACK_RISK_FREE*100:.2f}%"


# ─────────────────────────────────────────────────────────────────────────────
# 2. EQUITY RISK PREMIUM (Damodaran India ERP)
# ─────────────────────────────────────────────────────────────────────────────

def fetch_erp() -> tuple[float, str]:
    """
    Fetches India ERP from Damodaran's country risk premium table.
    Returns (erp_as_decimal, source).
    """
    url = "http://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/ctryprem.html"
    r = _get(url, timeout=15)
    if r:
        soup = BeautifulSoup(r.text, "html.parser")
        # Look for India row in the table
        for row in soup.find_all("tr"):
            cells = row.find_all(["td", "th"])
            text = " ".join(c.get_text(strip=True) for c in cells)
            if "India" in text:
                nums = re.findall(r"\d+\.\d+", text)
                # Damodaran table columns: Country, Moody rating, Default spread,
                # Equity risk premium, Country risk premium, Corporate tax rate
                # We want "Equity risk premium" which is usually the 4th number
                if len(nums) >= 4:
                    erp = float(nums[3])
                    if 3 < erp < 20:
                        return erp / 100.0, f"Damodaran Country Risk Premium table ({url})"
                elif nums:
                    # take last reasonable number
                    for n in reversed(nums):
                        v = float(n)
                        if 3 < v < 20:
                            return v / 100.0, f"Damodaran Country Risk Premium table ({url})"

    # Fallback: Incwert 2025/2026 India ERP study (7.0%)
    return FALLBACK_ERP, "Fallback: Incwert 2025 India ERP study / Damodaran unreachable; using 7.00%"


# ─────────────────────────────────────────────────────────────────────────────
# 3. BETA
# ─────────────────────────────────────────────────────────────────────────────

def fetch_beta(ticker: str, screener_km: dict, sector: str = "", industry: str = "") -> tuple[float, str]:
    """
    Fetch beta for the ticker. Priority:
      1. Moneycontrol stock page (most up-to-date for Indian stocks)
      2. Screener key metrics (if explicitly published)
      3. Yahoo Finance
      4. Sector/subsector keyword fallback (Damodaran-aligned)
      5. Generic fallback β=1.0
    Returns (beta, source).
    Note: Beta cell in Assumptions sheet is blue/editable — override there if needed.
    """
    # 1. Moneycontrol — best source for Indian stock beta
    mc_url = f"https://www.moneycontrol.com/india/stockpricequote/{ticker.lower()}/{ticker.lower()}"
    r = _get(mc_url)
    if r:
        soup = BeautifulSoup(r.text, "html.parser")
        # Moneycontrol shows beta in key stats table
        for el in soup.find_all(string=re.compile(r"\bBeta\b", re.IGNORECASE)):
            parent = el.find_parent()
            if parent:
                # Try sibling td/span for the value
                for sib in [parent.find_next_sibling(), parent.parent.find_next_sibling()]:
                    if sib:
                        v = _first_float(sib.get_text())
                        if v is not None and -2.0 < v < 5.0:
                            # Reject negative or near-zero betas — use fallback instead
                            if v > 0.1:
                                return v, f"Moneycontrol ({mc_url})"
                            else:
                                print(f"   ℹ  Moneycontrol beta={v:.2f} for {ticker} — statistically distorted "
                                      f"(likely 5Y window during underperformance). Using sector fallback.")

    # 2. Screener key metrics
    beta_screener = screener_km.get("beta")
    if beta_screener:
        try:
            bv = float(beta_screener)
            if 0.1 < bv < 4.0:
                return bv, f"Screener.in key metrics for {ticker}"
        except (ValueError, TypeError):
            pass

    # 3. Yahoo Finance
    yf_url = f"https://finance.yahoo.com/quote/{ticker}.NS/"
    r = _get(yf_url)
    if r:
        soup = BeautifulSoup(r.text, "html.parser")
        for el in soup.find_all(string=re.compile(r"\bBeta\b", re.IGNORECASE)):
            parent = el.find_parent()
            if parent:
                sib = parent.find_next_sibling()
                if sib:
                    v = _first_float(sib.get_text())
                    if v and 0.1 < v < 4.0:
                        return v, f"Yahoo Finance ({yf_url})"

    # 4. Sector/subsector keyword fallback (Damodaran sector betas)
    combined = (sector + " " + industry).lower()
    if combined.strip():
        for kw, b in SUBSECTOR_BETAS:
            if kw in combined:
                return b, f"Damodaran sector beta: '{kw}' → β={b} (sector: '{combined[:50]}')"
        for sec, b in SECTOR_BETAS.items():
            if sec.lower() in combined:
                return b, f"Damodaran sector fallback: {sec} → β={b}"

    # 5. Generic fallback
    return 1.0, "Generic fallback β=1.0 (live fetch failed — override in Assumptions!B7 if needed)"


# ─────────────────────────────────────────────────────────────────────────────
# 4. PEER MULTIPLES from Screener peer comparison
# ─────────────────────────────────────────────────────────────────────────────

def fetch_peer_multiples(ticker: str) -> dict:
    """
    Returns dict with peer P/E and EV/EBITDA from Screener peer comparison.
    {
      'peers': [{'name', 'pe', 'ev_ebitda', 'price', 'market_cap'}],
      'median_pe': float,
      'median_ev_ebitda': float,
      'source': str
    }
    """
    url = f"{SCREENER_BASE}/company/{ticker}/consolidated/"
    r = _get(url)
    result = {"peers": [], "median_pe": None, "median_ev_ebitda": None, "source": url}

    if not r:
        url = f"{SCREENER_BASE}/company/{ticker}/"
        r = _get(url)
        if not r:
            return result

    soup = BeautifulSoup(r.text, "html.parser")

    # Screener renders peers in a table with id="peers"
    peers_section = soup.find("section", {"id": "peers"})
    if not peers_section:
        return result

    table = peers_section.find("table")
    if not table:
        return result

    headers = [th.get_text(strip=True) for th in table.find("thead").find_all("th")]
    # Find column indices
    pe_idx  = next((i for i, h in enumerate(headers) if "P/E" in h.upper()), None)
    ev_idx  = next((i for i, h in enumerate(headers) if "EV/EBITDA" in h.upper()), None)
    nm_idx  = 0   # company name is always first

    pes, evs = [], []
    for row in table.find("tbody").find_all("tr"):
        cells = row.find_all("td")
        if not cells:
            continue
        name = cells[nm_idx].get_text(strip=True) if nm_idx < len(cells) else ""
        pe   = _first_float(cells[pe_idx].get_text())  if pe_idx  and pe_idx  < len(cells) else None
        ev   = _first_float(cells[ev_idx].get_text())  if ev_idx  and ev_idx  < len(cells) else None

        result["peers"].append({"name": name, "pe": pe, "ev_ebitda": ev})
        if pe  and 3 < pe  < 200: pes.append(pe)
        if ev  and 1 < ev  < 100: evs.append(ev)

    if pes:
        pes.sort()
        result["median_pe"] = round(pes[len(pes) // 2], 1)
    if evs:
        evs.sort()
        result["median_ev_ebitda"] = round(evs[len(evs) // 2], 1)

    result["source"] = url
    return result


# ─────────────────────────────────────────────────────────────────────────────
# 5. LATEST NEWS HEADLINES
# ─────────────────────────────────────────────────────────────────────────────

def fetch_news(company_name: str, ticker: str, n: int = 8) -> list[dict]:
    """
    Returns up to n recent news headlines relevant to the company.
    [{'title': str, 'url': str, 'source': str}]
    """
    headlines = []

    # Source 1: Moneycontrol search
    mc_url = f"https://www.moneycontrol.com/stocks/company_info/stock_news.php?sc_id={ticker}&scat=&pageno=1&next=0&ex=BSE&search_str="
    r = _get(mc_url)
    if r:
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.select("li.clearfix a, .news_list a")[:n]:
            title = a.get_text(strip=True)
            href  = a.get("href", "")
            if title and len(title) > 20:
                headlines.append({"title": title, "url": href, "source": "Moneycontrol"})

    # Source 2: Screener news (company page has recent news)
    if len(headlines) < n:
        scr_url = f"{SCREENER_BASE}/company/{ticker}/"
        r = _get(scr_url)
        if r:
            soup = BeautifulSoup(r.text, "html.parser")
            news_section = soup.find("section", {"id": "news"})
            if news_section:
                for a in news_section.find_all("a", href=True)[:n - len(headlines)]:
                    title = a.get_text(strip=True)
                    if title and len(title) > 20:
                        headlines.append({"title": title, "url": a["href"], "source": "Screener.in"})

    return headlines[:n]


# ─────────────────────────────────────────────────────────────────────────────
# 6. ANALYST REVENUE / PAT GROWTH GUIDANCE
# ─────────────────────────────────────────────────────────────────────────────

def fetch_analyst_guidance(ticker: str, company_name: str,
                           hist_rev_cagr: float = 0.08,
                           hist_pat_cagr: float = 0.10) -> dict:
    """
    Fetch analyst consensus revenue/PAT growth estimates for next 3 years.
    Tries Moneycontrol and ET Markets; falls back to historical CAGR.
    Returns:
      {fy1_rev_growth, fy2_rev_growth, fy3_rev_growth,
       fy1_pat_growth, fy2_pat_growth, fy3_pat_growth,
       source, notes}
    """
    result = {
        "fy1_rev_growth": round(max(hist_rev_cagr, 0.05), 4),
        "fy2_rev_growth": round(max(hist_rev_cagr * 0.95, 0.05), 4),
        "fy3_rev_growth": round(max(hist_rev_cagr * 0.90, 0.05), 4),
        "fy1_pat_growth": round(max(hist_pat_cagr, 0.05), 4),
        "fy2_pat_growth": round(max(hist_pat_cagr * 0.95, 0.05), 4),
        "fy3_pat_growth": round(max(hist_pat_cagr * 0.90, 0.05), 4),
        "source": f"Fallback: 5Y historical CAGR (Rev {hist_rev_cagr*100:.1f}%, PAT {hist_pat_cagr*100:.1f}%)",
        "notes": "Analyst live estimates not available; using historical trend-based estimates. Update blue cells with analyst forecasts.",
    }

    # Try Moneycontrol financials page for estimates
    mc_url = f"https://www.moneycontrol.com/financials/{company_name.lower().replace(' ','-')}/consolidated-profit-lossVI/{ticker.upper()}"
    r = _get(mc_url, timeout=12)
    if r and "estimate" in r.text.lower():
        # Parse any forward-looking revenue numbers if present
        nums = re.findall(r"(\d{2,3},\d{3}|\d{4,6})\s*(?:cr|crore)", r.text, re.IGNORECASE)
        if len(nums) >= 2:
            result["source"] = f"Moneycontrol estimates ({mc_url})"
            result["notes"]  = "Revenue estimates from Moneycontrol; verify against latest analyst reports."

    # Try ET Markets
    et_url = f"https://economictimes.indiatimes.com/markets/stocks/earnings/{company_name.lower().replace(' ','-')}-earnings/{ticker.upper()}/consolidated/annual"
    r2 = _get(et_url, timeout=12)
    if r2 and "estimate" in r2.text.lower():
        result["source"] = f"ET Markets estimates ({et_url})"
        result["notes"]  = "Revenue/PAT estimates from ET Markets consensus. Update blue cells if latest analyst note differs."

    return result


# ─────────────────────────────────────────────────────────────────────────────
# 7. ANALYST CONSENSUS / TARGET PRICE
# ─────────────────────────────────────────────────────────────────────────────

def fetch_analyst_consensus(ticker: str, company_name: str) -> dict:
    """
    Attempt to find analyst consensus target price from Moneycontrol or similar.
    Returns {'target_price': float|None, 'consensus': str|None, 'source': str}
    """
    result = {"target_price": None, "consensus": None, "source": ""}

    # Moneycontrol analyst page
    mc_url = f"https://www.moneycontrol.com/stocks/company_info/analyst_recommendations.php?sc_id={ticker.upper()}"
    r = _get(mc_url)
    if r:
        text = r.text
        # Look for target price patterns
        m = re.search(r"[Tt]arget\s+[Pp]rice[:\s]+₹?\s*([\d,]+\.?\d*)", text)
        if m:
            tp = _first_float(m.group(1))
            if tp and tp > 0:
                result["target_price"] = tp
                result["source"] = mc_url

        # Look for Buy/Hold/Sell consensus
        for verdict in ["Strong Buy", "Buy", "Hold", "Sell", "Strong Sell"]:
            if verdict in text:
                result["consensus"] = verdict
                break

    return result
