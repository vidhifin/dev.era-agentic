# 🇮🇳 Indian Equity Research Analyst — Setup & Usage Guide

## What This Does
This tool fetches live financial data from **Screener.in** for any NSE/BSE listed company,
automatically detects the company type, runs the appropriate valuation model(s), and generates
a professional multi-sheet **Excel report** with a plain-English summary.

---

## Step 1: Install Python (one-time)
- Download Python 3.9+ from https://www.python.org/downloads/
- Make sure to check **"Add Python to PATH"** during installation

## Step 2: Install dependencies (one-time)
Open your terminal / command prompt, navigate to this folder, and run:
```bash
pip install -r requirements.txt
```

---

## Step 3: Run the tool

### Basic usage (auto-detects company type):
```bash
python equity_analyst.py RELIANCE
python equity_analyst.py HDFCBANK
python equity_analyst.py TCS
python equity_analyst.py DMART
python equity_analyst.py COALINDIA
```

### With options:
```bash
# Force standalone (non-consolidated) financials
python equity_analyst.py RELIANCE --standalone

# Override company type (if auto-detection is wrong)
python equity_analyst.py RELIANCE --type Manufacturing

# Specify output filename
python equity_analyst.py TCS --output TCS_analysis_April2026.xlsx
```

### All company type options for --type flag:
- `Manufacturing`     → DCF + EV/EBITDA + P/E
- `Banks`             → P/B Excess Return + DDM
- `SaaS`              → EV/Revenue + EV/EBITDA + P/E
- `Real Estate`       → NAV + EV/EBITDA
- `Commodities`       → EV/EBITDA + P/E
- `Infrastructure`    → DCF + EV/EBITDA
- `Startups`          → VC Method + EV/Revenue
- `Holding Companies` → SOTP + P/B Excess Return

---

## Output: Excel Report Structure

| Sheet                 | Contents                                              |
|-----------------------|-------------------------------------------------------|
| **Dashboard**         | Company overview, key metrics, verdict, all results   |
| **Financial Data**    | P&L, Balance Sheet, Cash Flow from Screener.in        |
| **Assumptions**       | All model inputs (edit yellow cells to run scenarios) |
| **DCF / Model sheets**| Year-by-year projections + sensitivity for each model |
| **Plain English Summary** | Simple-language explanation + risks             |

---

## Valuation Verdict

| Verdict        | Meaning                                            |
|----------------|----------------------------------------------------|
| 🟢 UNDERVALUED | Intrinsic value > Current price by >20%            |
| 🟡 FAIRLY PRICED | Intrinsic value within ±20% of current price     |
| 🔴 OVERVALUED  | Current price > Intrinsic value by >20%            |

---

## Assumptions You Can Tweak (in the Assumptions Sheet)

All yellow cells in the **Assumptions sheet** are editable. Key ones:

- **Risk-Free Rate**: Update to current 10-yr G-Sec yield (RBI website)
- **Equity Risk Premium**: Typically 5-7% for India
- **Terminal Growth Rate**: Conservative = 4.5%, Moderate = 5.5%
- **Sector Multiples** (P/E, EV/EBITDA): Update to current industry medians
  - Source: BSE/NSE sector data, NSE India website, Moneycontrol peer comparison

> **Note**: After editing assumptions, re-run the script — the Excel always reflects
> the latest calculation. The assumptions sheet shows the defaults used.

---

## Data Sources

- **Financial data**: Screener.in (real-time, free, no API key needed)
- **Risk-free rate**: RBI's 10-yr benchmark G-Sec yield
- **Sector multiples**: NSE India sectoral indices & Damodaran India data
- **Equity risk premium**: Based on Damodaran's India ERP estimates

---

## Important Disclaimers

⚠ **This tool is for educational/research purposes only.**
- It is NOT investment advice
- Models use assumptions that may not hold in practice
- Past financial performance does not guarantee future results
- Always consult a SEBI-registered investment advisor before investing
- Screener.in data is sourced from company filings — verify key numbers independently

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `ModuleNotFoundError` | Run `pip install -r requirements.txt` |
| `Demo data used` | Normal in restricted environments; works on your local machine |
| Company not found | Check the exact NSE ticker at nseindia.com |
| Wrong company type | Use `--type` flag to override |
| Very low DCF value | Company may be CapEx-heavy; check FCF vs Net Profit |

---

## Example Tickers to Try

```
RELIANCE    → Oil & Retail Conglomerate (try --type Manufacturing)
HDFCBANK    → Private Bank
TCS         → IT Services (try --type SaaS)
COALINDIA   → Commodities
DLF         → Real Estate
NTPC        → Infrastructure
BAJFINANCE  → NBFC/Bank
DMART       → Consumer Retail (Manufacturing)
```
