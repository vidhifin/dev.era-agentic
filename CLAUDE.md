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
# Check current data state
python3 era-agentic/check_db_status.py    # completeness report (works from ERA/ dir)
python3 india_market.py --status          # raw DB stats

# Periodic maintenance (run in order, stop stock_server.py first)
python3 india_market.py --fill-gap        # fill recent price gap via yfinance (~5-10 min)
python3 india_market.py --enrich-gaps     # targeted gap-fill: re-scrape + yfinance for
                                          # companies missing D&A/PBT/cash in latest year (~60 min)
python3 india_market.py --fix-cash        # yfinance fallback for still-null cash rows (~25 min)
python3 india_market.py --benchmarks      # recompute sector benchmarks (fast, always last)

# Annual FY refresh (run every April-May after companies publish March-year results)
# --update-latest finds companies whose latest annual year < current FY and re-scrapes them.
# Equivalent to --financials but skips companies that already have current-year data.
python3 india_market.py --update-latest   # re-scrape stale companies + recompute benchmarks (~2-4 hrs)

# Full re-scrape (slow, use only when major Screener.in data has changed)
python3 india_market.py --financials      # re-scrape all financials (2-4 hrs)
python3 india_market.py --fill-gap --gap-from 2024-07-06
python3 india_market.py --enrich          # full valuation enrichment (2-4 hrs)

# Start the dashboard server
python3 stock_server.py                   # opens at http://localhost:5050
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
                 shares_outstanding, cash_equivalents, profit_before_tax, tax_expense,
                 cash_from_financing, book_value_per_share)
corporate_actions (symbol, date, action_type PK, value, remarks)
shareholding    (symbol, quarter_end PK, promoter_pct, fii_pct, dii_pct, public_pct, total_shares)
fetched_dates   (date PK)  -- tracks which bhavcopy dates were attempted
sector_benchmarks (sector, metric PK, value, updated_date)
                   -- metrics: roe_median, pat_margin_median, fcf_to_pat_median,
                   --          da_to_revenue_median, eff_tax_rate_median
```

**Critical**: `quarter = 0` for annual records, `1–4` for quarterly. DuckDB PRIMARY KEY enforces NOT NULL — using `None` will silently fail all inserts.

> **`companies` also has** `exchange`, `bse_code`, `cap_category`, `avg_mcap_cr`;
> **`financials` has 34 columns** (4 PK + 30 data — see `_FIN_COLS`). **App data
> (users, watchlists, caches, and the DQ + Data-Ops console tables) lives in
> Postgres**, not DuckDB. The full picture — analytics DuckDB schema, the Postgres
> app DB, the shared dev/prod topology, dev-DB isolation, and the copy-swap write
> model — is in **`DB_ARCHITECTURE.md`** (keep it in sync with schema changes).

### Valuation fields (populated by `--enrich` or `rescrape_nulls.py`)
| Column | Source | Unit | Notes |
|---|---|---|---|
| `operating_cash_flow` | Screener.in CF table | ₹ Cr | Cash from operations |
| `capital_expenditure` | Screener.in CF (investing proxy) → yfinance override | ₹ Cr | abs(investing CF); positive = outflow |
| `depreciation_amortisation` | Screener.in P&L | ₹ Cr | D&A line item |
| `profit_before_tax` | Screener.in P&L | ₹ Cr | PBT |
| `tax_expense` | Computed: PBT − PAT | ₹ Cr | |
| `shares_outstanding` | Computed: net_profit × 1e7 ÷ EPS | count | Latest year overridden by yfinance |
| `cash_equivalents` | Screener.in Balance Sheet | ₹ Cr | Cash & bank balances |
| `cash_from_financing` | Screener.in CF table | ₹ Cr | Cash from financing activities (negative = outflow) |
| `book_value_per_share` | Screener.in Ratios table → fallback: equity × 1e7 ÷ shares_outstanding | ₹/share | Populated by `scrape_book_value.py` |

## Data Sources & Coverage

| Table | Source | Coverage |
|---|---|---|
| companies | NSE EQUITY_L.csv (`load_companies`) + BSE List-of-Scrips API (`load_bse_companies.py`) | ~5,013 symbols: ~2,393 NSE + ~2,620 BSE-only |
| prices | yfinance daily (`.NS`/`.BO`) on top of a frozen NSE-bhavcopy history | 1996–present, ~18.5M rows, ~7,000 symbols |
| financials | Screener.in scrape (NSE slug, or `bse_code` for BSE) | ~4,700 companies (NSE + BSE) |
| shareholding | Screener.in scrape | quarterly |
| corporate_actions | NSE API (partially working) | dividends only; splits/bonuses ≈ 0 |

### Live data pipeline (what actually runs — read this before trusting older notes)
- **Prices are pulled DAILY via yfinance**, not bhavcopy. The EC2 crontab runs
  `server_update.sh` (`30 11 * * 1-5`, 5 PM IST): stop API → `india_market.py
  --fill-gap --gap-from <last_date>` (yfinance, both `.NS` and `.BO`) → recompute
  benchmarks → restart API → MotherDuck sync → S3 backup. **Bhavcopy is now only
  the frozen 1996–~2024 historical base** already in the DB; the bhavcopy path
  (`--update`) and `update_daily.sh`/`install_cron.sh` (macOS launchd) are
  **DEPRECATED** and not used.
- **yfinance is also** the cash/capex fallback for financials. **Screener.in has
  no price role** — it is the source for financials + shareholding only.
- **Financials**: monthly `cron_refresh_financials.sh` (9th, non-destructive
  reconciliation). **Cap category**: semi-annual `cap_refresh.sh` (AMFI). **BSE
  universe**: run `load_bse_companies.py` (idempotent; refresh periodically to
  pick up new BSE listings — it was historically a manual one-off, now committed).
- Bhavcopy/yfinance prices are **unadjusted** (splits/bonuses show as sudden drops).

## Architecture Notes

### india_market.py
- `build_price_history()` uses a write-queue pattern: 3 download threads feed a `queue.Queue`, one dedicated writer thread drains it — avoids DuckDB concurrent-write errors.
- `_scrape_financials()` classifies Screener.in tables by row label content (not section IDs), handling both annual P&L and balance sheet in one pass.
- `_classify_table()` uses word-boundary regex for "revenue" (`\brevenue\b`) to avoid false-positive matches on KPI table rows like "annualized ai services revenueusd billion" — which previously overwrote good P&L data with nulls.
- `_normalise_date()` handles all NSE date formats (DD-Mon-YYYY, YYYY-MM-DD, DD/MM/YYYY).

### Maintenance scripts (era-agentic/)
- `rescrape_nulls.py` — re-scrapes Screener.in for symbols with null EPS/revenue, or `--all` for full refresh. Also adds `cash_from_financing` column migration. Run after fixing scraper bugs.
- `backfill_eps.py` — Phase 0: fills null annual EPS from quarterly sums (no internet). Phase 1: yfinance (NOTE: does not work for Indian NSE stocks — income_stmt returns empty).
- `check_db_status.py` — quick completeness report for financials table.
- `load_bse_companies.py` — (re)load the BSE-only universe from BSE's List-of-Scrips API into `companies` (`exchange='BSE'`, `bse_code`). Idempotent; run after the NSE load and periodically for new listings.
- **`DATA_QUALITY_TODO.md`** — running checklist of outstanding data-accuracy work (the #1 priority). Keep it updated as items close; the admin panel is the live signal.
- `data_quality.py` — **post-refresh validation.** Reads `india_market.duckdb` read-only, flags missing/stale/wrong data (price freshness & coverage, non-positive/outlier prices, financials null-rate regression vs. the previous run, stale financials, shareholding ≠100%, equity≠EC+reserves, PAT>PBT), writes flags to `data_quality.duckdb`, prints a report, exits 0/2/3 (clean/warn/error). Wired as the final step of `server_update.sh` (alerts via `ERA_ALERT_WEBHOOK` on errors). Run manually anytime: `python3 data_quality.py`.

### stock_server.py
- Single-threaded Flask (`threaded=False`) with one persistent DuckDB read-only connection. DuckDB connections are not thread-safe — multi-threaded mode causes hangs on the second request.
- All responses are cached in-memory (1hr TTL) keyed by symbol.
- Symbols not in `companies` table (e.g. delisted/reorganised like `TATAMOTORS`) are still served if price rows exist.

### stock_analyzer.html
- Each ticker selection triggers a full page reload (`window.location.href = /?ticker=SYMBOL`) rather than in-place re-render — this was necessary to avoid Plotly state leakage between renders.
- Plotly traces use `scattergl` (WebGL) for price and P/E lines to handle 7,000+ daily data points without blocking the main thread.
- P/E is computed client-side: `price / most_recent_annual_EPS` for each date.
- Three-panel layout: Price (55%) / EPS bars (22%) / P/E line (23%).

### Data-Operations console & copy-swap write model
The FastAPI API opens `india_market.duckdb` **read-only**, so it never writes the
analytics DB directly. All writes — the daily/cron jobs **and** admin-triggered
console actions — go through **copy-swap** (`swap_writer.py`): copy live → scratch,
write the scratch (`LOCAL_DB_PATH` override), `CHECKPOINT`, atomic `rename` (keep
`<db>.prev`), then POST the API `/internal/db/reopen` (token-gated; reconnects via a
generation counter — no restart, no downtime). Revert = `swap_writer.py --rollback`.

- **Worker** `era-server/data_worker.py` (pm2 `era-data-worker-{dev,prod}`, one per
  env) drains a Postgres `data_runs` queue via `FOR UPDATE SKIP LOCKED` (single
  writer); read-only jobs (`data_quality`) run in place.
- **Admin console** `/admin/data-ops` (role `data_admin`, `require_data_admin`):
  monitor every run, trigger jobs (whole-universe or filtered by company / date-range /
  `--merge-mode`), in-portal edit, change-log + **revert**, upload-CSV-to-resolve a
  flagged issue, and **review-before-apply** (`needs_review` → Apply/Reject). Destructive
  ops (overwrite-edit / revert / apply) require a **step-up** token (`/api/auth/stepup`).
- **Change-log**: overwrites of existing good data are snapshotted to S3
  (`changelogs/<date>/<run>.csv`) + indexed in Postgres `changelog_entries` — browsable + revertible.
- **dev-DB isolation**: dev uses its own `india_market_dev.duckdb` copy; prod uses the
  canonical file. The live DB is resolved in exactly one place — **`db_config.resolve_live_db(role)`**
  (`ERA_LIVE_DB` → `LOCAL_DB_PATH` → role-derived prod/dev file, realpath'd), NOT the
  deploy-reset checkout symlink and NOT a hardcoded path. `data_worker._live_db()` calls it.
- **One write path**: every analytics write — console **and** cron — enqueues a `data_runs`
  job that the single per-env worker runs via `swap_writer.copy_swap` (the worker is the only
  caller of the engine; no script writes in place or stops the API). Crons are thin wrappers:
  they `source cron_lib.sh` (one role decision + `run_job`) and call **`trigger_job.py`** (CLI
  twin of `POST /api/admin/data/run`; `--wait`s, refuses a prod write without
  `--confirm-prod-write`). Converted: `server_update`, `cron_refresh_financials`,
  `refresh_universe`, `cap_refresh`, `refresh_chunk`, `backfill_splits`, `rescrape_stale`.
  Who/when/output is audited in `data_runs` for both cron and console runs. See
  **`DB_ARCHITECTURE.md`** ("One write path") for details + migrations.
- **Direct live-DB writes are LOCKED OUT** (`db_lock.py`). The ingest entrypoints
  (`ingest_company.py`, `batch_ingest.py`, `ingest_bulk.py`) call
  `acquire_live_write_or_refuse()` at startup: a direct `--db-path <live>` write is
  refused fast (an `fcntl.flock` the worker holds for its whole copy-swap) with a
  **"use the queue"** message — enqueue via `trigger_job.py` / Admin → Data Ops
  instead. This is the guard against the concurrent-manual-write corruption incident.
  Escape hatch (not recommended): `--force-live-write`.

## Testing & CI — keep tests in sync with code/DB

CI runs on **`development`** (PRs + direct pushes) and PRs to `main`:
- `test.yml` — backend pytest + Playwright e2e. Starts the FastAPI backend against
  `tests/fixtures/seed.duckdb`, **builds + starts the Next frontend** on :3000
  (its `/api/*` proxies to the backend), seeds a test user + mints a JWT, and runs
  the gated-dashboard e2e.
- `frontend-ci.yml` — Next type-check + production build (`npm install`, not `npm ci`,
  for the per-platform lightningcss native).

**When you change the DB schema or a query** (e.g. add a column the API reads):
the seed fixture is a frozen snapshot and will go stale — CI fails with
`Binder Error: column X not found`. Regenerate it:
- One-click: **Actions → "Refresh test seed DB" → Run workflow** (rebuilds from the
  live box DB and opens a PR). See `.github/workflows/seed-refresh.yml`.
- Or locally: `python3 scripts/build_seed_db.py --src <current india_market.duckdb>`
  then commit `tests/fixtures/seed.duckdb`. (A local `india_market.duckdb` may itself
  be stale — the box's is authoritative.)

**When you change the dashboard UI**, update `tests/frontend/test_dashboard_e2e.py`
(it asserts on real selectors — the ticker `<h1>`, price, section nav). The e2e
module self-skips if the frontend isn't reachable, so local backend-only runs stay green.

## Future Considerations (Reminders)

- **FinGPT sentiment model** — FinGPT (github.com/AI4Finance-Foundation/FinGPT) is a fine-tuned
  Llama2-7b/13b model for financial NLP (sentiment, headline classification, NER). It has NO
  valuation capability. The ONE concrete use case for this stack: replace Claude Haiku with a
  locally-run FinGPT sentiment model for bulk news headline scoring in the Chrome extension /
  news_agent — saving Claude API costs when processing high volumes of headlines.
  **Revisit when**: Claude API bill for news analysis grows noticeably, or when we want an
  offline-capable mode. The model is ~7B params and runs on a Mac M-series with ~8GB RAM.

## Known Gaps & Next Steps

### Data state as of April 2026 (post rescrape_nulls --all + --dividends run)

| Field | Null % (FY2015+) | Note |
|---|---|---|
| eps | 1.9% | 394 records, 156 companies — micro-caps not on Screener.in |
| revenue | 0.5% | Same root cause as EPS |
| operating_cash_flow | 1.7% | |
| cash_from_financing | 2.9% | |
| cash_equivalents | 60.9% (FY2015-20 + FY2025) | FY2021-24 only 5-7% null; see below |
| shares_outstanding | 2.6% | Computed from EPS/net_profit; null when EPS is null |

### cash_equivalents gap — root causes and fix

`cash_equivalents` appears 60.9% null but this is misleading:
- **FY2015-2020**: 100% null — these years were scraped before the `cash_equivalents` column existed. Pre-FY2021 cash data is not worth recovering (ancient BS).
- **FY2021-2024**: ~5-7% null — acceptable; Screener.in BS row not found for those companies.
- **FY2025**: 98% null — two root causes:
  1. The Screener.in BS scrape ran before most FY2025 results were published.
  2. A **year-mapping bug** in `build_cash_from_yfinance()` mapped March 2025 dates to `year=2024` instead of `year=2025`, so `--fix-cash` never updated FY2025 rows. **Fixed April 2026.**

**To fix FY2025 cash_equivalents** (stop stock_server.py first):
```bash
python3 india_market.py --enrich-gaps   # Step 1: re-scrape Screener.in for ~2140 companies (~60 min)
python3 india_market.py --fix-cash      # Step 2: yfinance fallback for still-null rows (~25 min)
python3 india_market.py --benchmarks    # Step 3: recompute sector benchmarks (fast)
```

### Price gap

Bhavcopy data covers to ~Jul 2024; yfinance gap-fill brings it to present. Run periodically:
```bash
python3 india_market.py --fill-gap      # fill gap from 2024-07-06 to today (~5-10 min)
```

### Dividends / corporate actions

- 22,423 dividend records for 1,649/2,365 companies (from `--dividends` flag run).
- ~716 companies have no dividend history — they are genuinely non-dividend-paying stocks.
- Bonus issues / stock splits: still ~0 reliable records. NSE API requires session cookies.
  Price adjustments for splits/bonuses must be done manually or via a paid data source.

### Other permanent limitations

- **Pre-FY2015 financials** — Screener.in provides ~10 years of history only. Price data goes to 1996 but fundamentals start at ~FY2015. No free alternative.
- **111 stale companies** (latest financial year < FY2024) — these are micro-caps / delisted / shell companies genuinely absent from Screener.in. Re-scraping won't help.
- **TATAMOTORS** — reorganised / delisted; has price data but no annual financials in DB.
- **Screener.in rate limiting** — `SCRAPE_DELAY = 1.2s` between requests; reduce carefully.
