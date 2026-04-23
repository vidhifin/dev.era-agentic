"""
EquityLens — Screener.in Financial Data Client
Fetches P&L, Balance Sheet, Cash Flow and key metrics.
Adapted from equity_analyst.py for standalone use.
"""
from __future__ import annotations
import re, json, statistics
from typing import Optional, List, Dict
import requests
from bs4 import BeautifulSoup
from config import SCREENER_BASE, SCREENER_HEADERS

_SESSION = requests.Session()
_SESSION.headers.update(SCREENER_HEADERS)


# ─────────────────────────────────────────────────────────────────────────────
# RAW FETCHER
# ─────────────────────────────────────────────────────────────────────────────

class ScreenerFetcher:
    def __init__(self, ticker: str, consolidated: bool = True):
        self.ticker      = ticker.upper()
        self.consolidated = consolidated

    def fetch(self) -> dict:
        suffix = "/consolidated/" if self.consolidated else "/"
        urls = [
            f"{SCREENER_BASE}/company/{self.ticker}{suffix}",
            f"{SCREENER_BASE}/company/{self.ticker}/",
        ]
        for url in urls:
            try:
                r = _SESSION.get(url, timeout=20)
                if r.status_code == 200 and "screener" in r.url:
                    print(f"   ✅ Fetched: {r.url}")
                    return self._parse(r.text, r.url)
            except Exception as e:
                print(f"   ⚠  {url}: {e}")
        raise RuntimeError(f"Could not fetch {self.ticker} from Screener.in")

    def _parse(self, html: str, source_url: str) -> dict:
        soup = BeautifulSoup(html, "html.parser")
        raw  = {
            "ticker":       self.ticker,
            "source_url":   source_url,
            "company_info": self._company_info(soup),
            "key_metrics":  self._key_metrics(soup),
        }
        # Screener.in uses hyphenated IDs; map our internal keys to HTML IDs
        section_map = {
            "profit_loss":   ["profit-loss",   "profit_loss"],
            "balance_sheet": ["balance-sheet",  "balance_sheet"],
            "cash_flow":     ["cash-flow",       "cash_flow"],
            "ratios":        ["ratios"],
            "shareholding":  ["shareholding"],
        }
        for key, html_ids in section_map.items():
            raw[key] = self._table(soup, html_ids)
        return raw

    def _company_info(self, soup) -> dict:
        info = {}
        name_el = soup.find("h1")
        if name_el:
            info["name"] = name_el.get_text(strip=True)
        about = soup.find("div", {"class": "about"})
        if about:
            info["about"] = about.get_text(" ", strip=True)[:600]
        # sector / industry — try multiple selector patterns Screener uses
        for a in soup.select("div.company-links a, .company-info a, .company-profile a, a[href*='/sector/'], a[href*='/industry/']"):
            href = a.get("href", "")
            if "/sector/" in href:
                info["sector"] = a.get_text(strip=True)
            elif "/industry/" in href:
                info["industry"] = a.get_text(strip=True)
        # Fallback: search all links on page for sector/industry hrefs
        if "sector" not in info or "industry" not in info:
            for a in soup.find_all("a", href=True):
                href = a.get("href", "")
                if "/sector/" in href and "sector" not in info:
                    info["sector"] = a.get_text(strip=True)
                elif "/industry/" in href and "industry" not in info:
                    info["industry"] = a.get_text(strip=True)
        return info

    def _key_metrics(self, soup) -> dict:
        km: dict = {}
        for li in soup.select("#top-ratios li"):
            name_el  = li.find("span", {"class": "name"})
            value_el = li.find("span", {"class": "value"}) or li.find("span", {"class": "number"})
            if name_el and value_el:
                key = name_el.get_text(strip=True).lower().replace(" ", "_").replace(".", "").replace("/", "_")
                val = value_el.get_text(strip=True).replace(",", "").replace("₹", "").replace("%", "").strip()
                try:
                    km[key] = float(val)
                except ValueError:
                    km[key] = val
        # Friendly aliases
        aliases = {
            "market_cap":             "market_cap_cr",
            "current_price":          "current_price",
            "high_/_low":             "52w_high_low",
            "stock_p_/_e":            "pe_ratio",
            "book_value":             "book_value",
            "dividend_yield":         "dividend_yield",
            "roce":                   "roce",
            "roe":                    "roe",
            "face_value":             "face_value",
        }
        for raw_key, alias in aliases.items():
            if raw_key in km:
                km[alias] = km[raw_key]
        # parse current price from 52w range if missing
        if "current_price" not in km:
            for el in soup.select(".company-links span, .current-price, #current-price"):
                v = el.get_text(strip=True).replace(",", "").replace("₹", "")
                try:
                    km["current_price"] = float(v)
                    break
                except ValueError:
                    pass
        return km

    def _table(self, soup, section_id) -> dict:
        # Accept either a single ID string or a list of candidates
        ids = section_id if isinstance(section_id, list) else [section_id]
        section = None
        for sid in ids:
            # Screener uses both <section> and <div> with these IDs
            section = soup.find("section", {"id": sid}) or soup.find("div", {"id": sid})
            if section:
                break
        if not section:
            return {"headers": [], "rows": {}}
        table = section.find("table")
        if not table:
            return {"headers": [], "rows": {}}

        thead = table.find("thead")
        headers = []
        if thead:
            headers = [th.get_text(strip=True) for th in thead.find_all("th")]

        rows: Dict[str, List] = {}
        tbody = table.find("tbody")
        if tbody:
            for tr in tbody.find_all("tr"):
                cells = tr.find_all("td")
                if not cells:
                    continue
                row_name = cells[0].get_text(strip=True)
                values   = []
                for cell in cells[1:]:
                    raw = cell.get_text(strip=True).replace(",", "").replace("%", "")
                    try:
                        values.append(float(raw))
                    except ValueError:
                        values.append(None)
                rows[row_name] = values
        return {"headers": headers, "rows": rows}


# ─────────────────────────────────────────────────────────────────────────────
# FINANCIAL EXTRACTOR
# ─────────────────────────────────────────────────────────────────────────────

class FinancialExtractor:
    """Derives clean financial metrics from raw Screener data."""

    def __init__(self, raw: dict):
        self.raw = raw
        self.km  = raw.get("key_metrics", {})
        self.ci  = raw.get("company_info", {})

    # ── helpers ───────────────────────────────────────────────────────────────

    def _series(self, section: str, row: str) -> List[float]:
        rows = self.raw.get(section, {}).get("rows", {})
        return [v for v in rows.get(row, []) if v is not None]

    def _latest(self, section: str, row: str) -> Optional[float]:
        s = self._series(section, row)
        return s[-1] if s else None

    def _cagr(self, series: List[float]) -> Optional[float]:
        series = [v for v in series if v and v > 0]
        if len(series) < 2:
            return None
        n = len(series) - 1
        return (series[-1] / series[0]) ** (1 / n) - 1

    # ── key metrics ───────────────────────────────────────────────────────────

    @staticmethod
    def _to_float(val, default=0.0) -> float:
        """Safely convert a scraped value (possibly a string) to float."""
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, str):
            cleaned = val.replace(",", "").replace("₹", "").replace("%", "").replace("Cr", "").strip()
            try:
                return float(cleaned)
            except ValueError:
                return default
        return default

    def current_price(self) -> float:
        return self._to_float(self.km.get("current_price", 0.0))

    def market_cap(self) -> float:
        return self._to_float(self.km.get("market_cap_cr", 0.0))

    def shares_cr(self) -> float:
        """Shares outstanding in Crores."""
        sh = self._to_float(self.km.get("shares_outstanding", 0))
        if sh > 0:
            return sh
        mkt = self.market_cap()
        px  = self.current_price()
        if mkt and px:
            return mkt / px
        return 1.0

    def revenue(self) -> float:
        for row in ["Net Sales", "Revenue", "Sales", "Total Revenue",
                    "Revenue from Operations", "Gross Revenue", "Income from Operations",
                    "Net Revenue", "Total Income from Operations"]:
            v = self._latest("profit_loss", row)
            if v: return v
        # Partial match fallback: any row whose name contains 'revenue' or 'sales'
        rows = self.raw.get("profit_loss", {}).get("rows", {})
        for row_name, vals in rows.items():
            if any(kw in row_name.lower() for kw in ("revenue", "net sales", "gross sales")):
                s = [v for v in vals if v is not None]
                if s: return s[-1]
        return 0.0

    def revenue_series(self) -> List[float]:
        for row in ["Net Sales", "Revenue", "Sales", "Revenue from Operations",
                    "Gross Revenue", "Income from Operations", "Net Revenue",
                    "Total Revenue", "Total Income from Operations"]:
            s = self._series("profit_loss", row)
            if s: return s
        # Partial match fallback
        rows = self.raw.get("profit_loss", {}).get("rows", {})
        for row_name, vals in rows.items():
            if any(kw in row_name.lower() for kw in ("revenue", "net sales", "gross sales")):
                s = [v for v in vals if v is not None]
                if s: return s
        return []

    def ebitda(self) -> float:
        # Operating profit (preferred) or EBITDA
        for row in ["Operating Profit", "EBITDA", "EBIT", "PBDIT", "Profit before interest and tax"]:
            v = self._latest("profit_loss", row)
            if v: return v
        # Partial match fallback
        rows = self.raw.get("profit_loss", {}).get("rows", {})
        for row_name, vals in rows.items():
            if any(kw in row_name.lower() for kw in ("operating profit", "ebitda", "pbdit")):
                s = [v for v in vals if v is not None]
                if s: return s[-1]
        # Fallback: Net Profit + D&A + Interest + Tax
        np  = self.net_profit()
        da  = self._latest("profit_loss", "Depreciation") or 0
        int_= self.interest()
        tax = self._latest("profit_loss", "Tax") or 0
        if np:
            return np + da + int_ + tax
        return 0.0

    def ebitda_margin(self) -> float:
        rev = self.revenue()
        ebt = self.ebitda()
        return (ebt / rev) if rev else 0.0

    def net_profit(self) -> float:
        for row in ["Net Profit", "Profit after tax", "PAT", "Net Income",
                    "Profit After Tax", "Net profit", "Consolidated Net Profit"]:
            v = self._latest("profit_loss", row)
            if v: return v
        # Partial match fallback
        rows = self.raw.get("profit_loss", {}).get("rows", {})
        for row_name, vals in rows.items():
            if any(kw in row_name.lower() for kw in ("net profit", "profit after tax", "pat")):
                s = [v for v in vals if v is not None]
                if s: return s[-1]
        return 0.0

    def net_profit_series(self) -> List[float]:
        for row in ["Net Profit", "Profit after tax", "PAT", "Net Income",
                    "Profit After Tax", "Net profit"]:
            s = self._series("profit_loss", row)
            if s: return s
        # Partial match fallback
        rows = self.raw.get("profit_loss", {}).get("rows", {})
        for row_name, vals in rows.items():
            if any(kw in row_name.lower() for kw in ("net profit", "profit after tax")):
                s = [v for v in vals if v is not None]
                if s: return s
        return []

    def normalized_net_profit(self) -> float:
        """
        Same two-layer normalization as normalized_eps() but returns ₹ Cr figure.
        Layer A: If YoY jump > 50%, use prior year (catches demerger/exceptional gains).
        Layer B: If result > 1.6× market-implied PAT, cap at market-implied.
        """
        np_series = [v for v in self.net_profit_series() if v and v > 0]
        if not np_series:
            return 0.0

        # Layer A — YoY jump
        np_norm = np_series[-1]
        if len(np_series) >= 2:
            prev = np_series[-2]
            if prev > 0 and (np_series[-1] - prev) / prev > 0.50:
                np_norm = prev

        # Layer B — market-implied PAT cap
        px  = self.current_price()
        mpe = self.pe_ratio()
        sh  = self.shares_cr() or 1
        if px and mpe and mpe > 0:
            mkt_implied_pat = (px / mpe) * sh   # EPS × shares = PAT
            if mkt_implied_pat > 0 and np_norm > mkt_implied_pat * 1.6:
                np_norm = mkt_implied_pat

        return round(np_norm, 1)

    def interest(self) -> float:
        return self._latest("profit_loss", "Interest") or 0.0

    def debt(self) -> float:
        for row in ["Borrowings", "Long term borrowing", "Total Debt", "Long Term Borrowings"]:
            v = self._latest("balance_sheet", row)
            if v: return v
        return 0.0

    def cash(self) -> float:
        for row in ["Cash Equivalents", "Cash and Bank", "Cash & Cash Equivalents", "Cash"]:
            v = self._latest("balance_sheet", row)
            if v: return v
        return 0.0

    def capex(self) -> float:
        for row in ["Capital expenditure", "Capex", "Purchase of Fixed Assets", "Capital Expenditure"]:
            v = self._latest("cash_flow", row)
            if v: return abs(v)
        return 0.0

    def capex_series(self) -> List[float]:
        for row in ["Capital expenditure", "Capex", "Purchase of Fixed Assets"]:
            s = self._series("cash_flow", row)
            if s: return [abs(v) for v in s]
        return []

    def fcf_series(self) -> List[float]:
        """Operating CF minus Capex."""
        ocf_rows = ["Cash from Operating Activity", "Operating Cash Flow", "Net Cash from Operations"]
        ocf = []
        for row in ocf_rows:
            s = self._series("cash_flow", row)
            if s:
                ocf = s
                break
        capex = self.capex_series()
        if not ocf:
            return []
        n = min(len(ocf), len(capex)) if capex else len(ocf)
        if capex:
            return [ocf[i] - capex[i] for i in range(-n, 0)]
        return ocf[-n:]

    def median_fcf(self) -> float:
        fcf = [v for v in self.fcf_series() if v is not None]
        return statistics.median(fcf) if fcf else self.net_profit() * 0.7

    def roe(self) -> float:
        v = self._to_float(self.km.get("roe", 0))
        return v / 100 if v > 1 else v

    def roce(self) -> float:
        v = self._to_float(self.km.get("roce", 0))
        return v / 100 if v > 1 else v

    def pe_ratio(self) -> float:
        return self._to_float(self.km.get("pe_ratio", 0.0))

    def book_value(self) -> float:
        return self._to_float(self.km.get("book_value", 0.0))

    def dividend_yield(self) -> float:
        v = self._to_float(self.km.get("dividend_yield", 0))
        return v / 100 if v > 1 else v

    def revenue_growth_cagr(self, years: int = 5) -> Optional[float]:
        s = self.revenue_series()[-years - 1:]
        return self._cagr(s)

    def profit_growth_cagr(self, years: int = 5) -> Optional[float]:
        s = self.net_profit_series()[-years - 1:]
        return self._cagr(s)

    def normalized_eps(self) -> float:
        """
        Two-layer normalization to exclude one-time items (demergers, write-offs).
        Layer A: If YoY jump > 50%, use prior year.
        Layer B: If result > 1.6× market-implied EPS, use market-implied.
        """
        eps_row = self._series("profit_loss", "EPS in Rs")
        eps_series = [v for v in eps_row if v and v > 0]

        if not eps_series:
            sh = self.shares_cr() or 1
            np_s = [v for v in self.net_profit_series() if v and v > 0]
            eps_series = [v / sh for v in np_s] if np_s else []

        if not eps_series:
            raw_eps = self._to_float(self.km.get("eps", 0))
            eps_series = [raw_eps] if raw_eps and raw_eps > 0 else []

        if not eps_series:
            return 0.0

        # Layer A
        eps_norm = eps_series[-1]
        if len(eps_series) >= 2:
            prev = eps_series[-2]
            if prev > 0 and (eps_series[-1] - prev) / prev > 0.50:
                eps_norm = prev

        # Layer B
        px  = self.current_price()
        mpe = self.pe_ratio()
        if px and mpe and mpe > 0:
            mkt_implied = px / mpe
            if mkt_implied > 0 and eps_norm > mkt_implied * 1.6:
                eps_norm = mkt_implied

        return round(eps_norm, 2)

    def sector(self) -> str:
        return self.ci.get("sector", "")

    def industry(self) -> str:
        return self.ci.get("industry", "")

    def company_name(self) -> str:
        return self.ci.get("name", self.raw.get("ticker", ""))

    def to_summary(self) -> dict:
        """Compact dict of all key financials for Agent 1 to work with."""
        # Debug: show what P&L rows Screener returned (helps diagnose 0-revenue issues)
        pl_rows = list(self.raw.get("profit_loss", {}).get("rows", {}).keys())
        if pl_rows:
            print(f"   📋 P&L rows found ({len(pl_rows)}): {', '.join(pl_rows[:8])}" +
                  (f"... +{len(pl_rows)-8} more" if len(pl_rows) > 8 else ""))
        else:
            print("   ⚠  P&L table: NO ROWS FOUND — Screener HTML may have changed structure")
        return {
            "company":          self.company_name(),
            "ticker":           self.raw.get("ticker"),
            "sector":           self.sector(),
            "industry":         self.industry(),
            "current_price":    self.current_price(),
            "market_cap_cr":    self.market_cap(),
            "shares_cr":        round(self.shares_cr(), 1),
            "revenue_cr":       round(self.revenue(), 1),
            "ebitda_cr":        round(self.ebitda(), 1),
            "ebitda_margin_pct":round(self.ebitda_margin() * 100, 1),
            "net_profit_cr":          round(self.net_profit(), 1),           # raw (may include one-offs)
            "normalized_net_profit_cr": round(self.normalized_net_profit(), 1), # demerger/exceptional-adjusted
            "interest_cr":            round(self.interest(), 1),
            "debt_cr":                round(self.debt(), 1),
            "cash_cr":                round(self.cash(), 1),
            "capex_cr":               round(self.capex(), 1),
            "median_fcf_cr":          round(self.median_fcf(), 1),
            "roe_pct":                round(self.roe() * 100, 1),
            "roce_pct":               round(self.roce() * 100, 1),
            "pe_ratio":               self.pe_ratio(),
            "book_value":             self.book_value(),
            "dividend_yield_pct":     round(self.dividend_yield() * 100, 2),
            "normalized_eps":         self.normalized_eps(),
            "raw_eps":                self._to_float(self.km.get("eps", 0)),
            "revenue_cagr_5y_pct":    round((self.revenue_growth_cagr(5) or 0) * 100, 1),
            "profit_cagr_5y_pct":     round((self.profit_growth_cagr(5) or 0) * 100, 1),
        }
