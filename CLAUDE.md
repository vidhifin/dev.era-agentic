# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

A local Indian stock market analytics platform. Data is stored in a DuckDB database (`india_market.duckdb`) and served via a Flask REST API to a single-file HTML dashboard.

## Key Files

- `india_market.py` — Database builder. Downloads and stores all 5 tables. Run directly with flags.
- `stock_server.py` — Flask REST API server (port 5050). Serves data from DuckDB to the dashboard.
- `stock_analyzer.html` — Single-file dashboard (Plotly charts, vanilla JS). Served by Flask at `/`.

## Running the Stack

```bash
# Build / refresh the database
python3 india_market.py --status           # check current state
python3 india_market.py --financials       # re-scrape financials (2-4 hrs)
python3 india_market.py --fill-gap         # fill recent price gap via yfinance
python3 india_market.py --fill-gap --gap-from 2024-07-06
python3 india_market.py --enrich           # valuation enrichment (2-4 hrs)
python3 india_market.py --benchmarks       # recompute sector benchmarks (fast)

# Start the dashboard server
python3 stock_server.py                    # opens at http://localhost:5050
```

## Database Schema (`india_market.duckdb`)

```
companies       (symbol PK, company_name, sector, industry, isin, listing_date)
prices          (symbol, date PK, open, high, low, close, volume)
financials      (symbol, period, year, quarter PK,
                 revenue, net_profit, ebitda, eps,
                 assets, liabilities, equity, debt,
                 -- valuation fields added by --enrich:
                 operating_cash_flow, capital_expenditure, depreciation_amortisation,
                 shares_outstanding, cash_equivalents, profit_before_tax, tax_expense)
corporate_actions (symbol, date, action_type PK, value, remarks)
shareholding    (symbol, quarter_end PK, promoter_pct, fii_pct, dii_pct, public_pct, total_shares)
fetched_dates   (date PK)  -- tracks which bhavcopy dates were attempted
sector_benchmarks (sector, metric PK, value, updated_date)
                   -- metrics: roe_median, pat_margin_median, fcf_to_pat_median,
                   --          da_to_revenue_median, eff_tax_rate_median
```

**Critical**: `quarter = 0` for annual records, `1–4` for quarterly. DuckDB PRIMARY KEY enforces NOT NULL — using `None` will silently fail all inserts.

### Valuation fields (populated by `--enrich`)
| Column | Source | Unit | Notes |
|---|---|---|---|
| `operating_cash_flow` | Screener.in CF table | ₹ Cr | Cash from operations |
| `capital_expenditure` | Screener.in CF (investing proxy) → yfinance override | ₹ Cr | Positive = outflow |
| `depreciation_amortisation` | Screener.in P&L | ₹ Cr | D&A line item |
| `profit_before_tax` | Screener.in P&L | ₹ Cr | PBT |
| `tax_expense` | Computed: PBT − PAT | ₹ Cr | |
| `shares_outstanding` | Computed: net_profit × 1e7 ÷ EPS | count | Latest year overridden by yfinance |
| `cash_equivalents` | Screener.in Balance Sheet | ₹ Cr | Cash & bank balances |

## Data Sources & Coverage

| Table | Source | Coverage |
|---|---|---|
| companies | NSE EQUITY_L.csv | 2,364 symbols |
| prices | NSE Bhavcopy archives + yfinance gap-fill | 1996–present, ~9.5M rows |
| financials | Screener.in scrape | 2,360 companies, ~24,800 records |
| shareholding | Screener.in scrape | ~26,400 records |
| corporate_actions | NSE API (partially working) | ~14 records only |

Price data: Bhavcopy (NSE archives) covers up to ~Jul 2024. Gap from Jul 2024 → present is filled via yfinance (`fill_recent_gap()`). Bhavcopy data is **unadjusted** (raw prices — splits and bonus issues appear as sudden drops).

## Architecture Notes

### india_market.py
- `build_price_history()` uses a write-queue pattern: 3 download threads feed a `queue.Queue`, one dedicated writer thread drains it — avoids DuckDB concurrent-write errors.
- `_scrape_financials()` classifies Screener.in tables by row label content (not section IDs), handling both annual P&L and balance sheet in one pass.
- `_normalise_date()` handles all NSE date formats (DD-Mon-YYYY, YYYY-MM-DD, DD/MM/YYYY).

### stock_server.py
- Single-threaded Flask (`threaded=False`) with one persistent DuckDB read-only connection. DuckDB connections are not thread-safe — multi-threaded mode causes hangs on the second request.
- All responses are cached in-memory (1hr TTL) keyed by symbol.
- Symbols not in `companies` table (e.g. delisted/reorganised like `TATAMOTORS`) are still served if price rows exist.

### stock_analyzer.html
- Each ticker selection triggers a full page reload (`window.location.href = /?ticker=SYMBOL`) rather than in-place re-render — this was necessary to avoid Plotly state leakage between renders.
- Plotly traces use `scattergl` (WebGL) for price and P/E lines to handle 7,000+ daily data points without blocking the main thread.
- P/E is computed client-side: `price / most_recent_annual_EPS` for each date.
- Three-panel layout: Price (55%) / EPS bars (22%) / P/E line (23%).

## Future Considerations (Reminders)

- **FinGPT sentiment model** — FinGPT (github.com/AI4Finance-Foundation/FinGPT) is a fine-tuned
  Llama2-7b/13b model for financial NLP (sentiment, headline classification, NER). It has NO
  valuation capability. The ONE concrete use case for this stack: replace Claude Haiku with a
  locally-run FinGPT sentiment model for bulk news headline scoring in the Chrome extension /
  news_agent — saving Claude API costs when processing high volumes of headlines.
  **Revisit when**: Claude API bill for news analysis grows noticeably, or when we want an
  offline-capable mode. The model is ~7B params and runs on a Mac M-series with ~8GB RAM.

## Known Gaps & Next Steps

- **Shares outstanding** — not scraped; needed for market cap, P/B ratio, EV calculations.
- **Cash flow statements** — not in DB; needed for DCF valuation.
- **Corporate actions** — NSE API requires session cookies; only 14 records scraped. Splits/bonuses are not reflected in historical price adjustments.
- **Screener.in rate limiting** — `SCRAPE_DELAY = 1.2s` between requests; reduce carefully.
