"""
EquityLens — Configuration & Constants
"""
import os
from pathlib import Path

# Load .env file — try python-dotenv first, fall back to manual parse
_env_path = Path(__file__).parent / ".env"

def _load_env_file(path: Path):
    """Manually parse a .env file and set os.environ for any missing keys."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:   # don't override shell exports
            os.environ[key] = val

try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=_env_path, override=False)
except ImportError:
    _load_env_file(_env_path)   # dotenv not installed — parse manually

# ── Claude API ────────────────────────────────────────────────────────────────
ANTHROPIC_API_KEY   = os.getenv("ANTHROPIC_API_KEY", "")
AGENT1_MODEL        = "claude-sonnet-4-6"   # Valuation Specialist
AGENT2_MODEL        = "claude-sonnet-4-6"   # QC + Report Writer

# ── Fallback macro assumptions (used only if live fetch fails) ─────────────────
FALLBACK_RISK_FREE  = 0.0685   # ~6.85% — 10Y India G-Sec (2025 avg)
FALLBACK_ERP        = 0.0700   # ~7.00% — Damodaran India ERP 2025
FALLBACK_TAX_RATE   = 0.2500
FALLBACK_TERM_GROWTH = 0.0500  # 5% long-run nominal growth

# ── QC thresholds ─────────────────────────────────────────────────────────────
QC_BREACH_THRESHOLD = 0.50     # If |IV/CMP - 1| > 50%, Agent 2 re-verifies

# ── Screener.in ───────────────────────────────────────────────────────────────
SCREENER_BASE       = "https://www.screener.in"
SCREENER_HEADERS    = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

# ── External research URLs ─────────────────────────────────────────────────────
DAMODARAN_ERP_URL   = "http://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/ctryprem.html"
MONEYCONTROL_NEWS   = "https://www.moneycontrol.com/rss/results.xml"

# ── Sector beta defaults (keyword → beta) ─────────────────────────────────────
SUBSECTOR_BETAS = [
    ("tobacco",       0.70), ("cigarette",    0.70), ("fmcg",         0.70),
    ("consumer goods",0.75), ("paint",        0.75), ("pharma",       0.72),
    ("hospital",      0.75), ("diagnostic",   0.70), ("software",     0.95),
    ("it services",   0.90), ("saas",         1.10), ("bank",         0.90),
    ("nbfc",          0.95), ("insurance",    0.80), ("cement",       1.00),
    ("steel",         1.30), ("aluminium",    1.20), ("coal",         1.40),
    ("crude oil",     1.20), ("petroleum",    1.15), ("power",        0.80),
    ("infrastructure",0.85), ("real estate",  0.90), ("hotel",        1.05),
    ("aviation",      1.40), ("telecom",      0.85), ("auto",         1.10),
    ("tyre",          1.00), ("retail",       0.95), ("jewellery",    0.90),
]

SECTOR_BETAS = {
    "Manufacturing":      0.85,
    "Banks":              0.90,
    "SaaS":               1.10,
    "Real Estate":        0.90,
    "Commodities":        1.20,
    "Infrastructure":     0.75,
    "Startups":           1.40,
    "Holding Companies":  0.75,
}
