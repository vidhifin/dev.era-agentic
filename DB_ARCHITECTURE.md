# Database Architecture — ERA AI / Intrynsic

Two distinct stores:

1. **Analytics — DuckDB (`india_market.duckdb`)** — market data (prices, financials,
   shareholding, …). Served **read-only** by the API; written only by batch jobs.
2. **App / transactional — Postgres (RDS)** — users, watchlists, news/valuation
   caches, and the **Data-Quality + Data-Operations console** tables. See the
   [Postgres](#postgres--app-data--data-ops-console) section.

## Analytics engine (DuckDB)

| Mode | Engine | Config |
|---|---|---|
| Local | DuckDB (on-disk) | `india_market.duckdb` |
| Cloud | MotherDuck | `MOTHERDUCK_DB` (S3 mirror via `server_update.sh`) |

Switched via `DB_MODE=local|online`. The live path comes from `LOCAL_DB_PATH`
(set per-env in `ecosystem.config.cjs`), **not** the checkout symlink.

### Topology (one EC2 box, two environments)
- `~/era-agentic` (tracks `main`) → **prod** API :5050 / web :3000 → intrynsic.ai
- `~/era-dev` (tracks `development`) → **dev** API :5051 / web :3001 → dev.intrynsic.ai
- **Prod** uses the canonical `/home/ubuntu/india_market.duckdb`; **dev** uses its
  OWN copy `/home/ubuntu/india_market_dev.duckdb` (isolated so console writes/edits
  are tested on dev without touching prod). Each env's API + worker resolve their DB
  by role via `LOCAL_DB_PATH`.

### Write model — copy-swap (no API downtime)
The API holds a **read-only** DuckDB handle, so nothing writes it in place. Every
write (the daily/cron jobs **and** the Data-Ops worker) goes through `swap_writer.py`:
**copy live → `<db>.new` → write the scratch → `CHECKPOINT` → atomic `rename` (keep
`<db>.prev`) → POST the API `/internal/db/reopen`** (token-gated; the API reconnects
its read-only handle via a generation counter — no restart). Atomic, no downtime,
and instantly revertible (`swap_writer.py --rollback` swaps `.prev` back). A single
per-env worker + `FOR UPDATE SKIP LOCKED` job claiming guarantees one writer at a time.

### One write path — everything enqueues, the worker executes
There is exactly **one** way the analytics DB is written, and **one** place each
concern lives:

- **DB-path resolution** → `db_config.resolve_live_db(role)` is the *single* resolver.
  Order: `ERA_LIVE_DB` override → `LOCAL_DB_PATH` (what the API opens, per-env) →
  role-derived (`dev`→`india_market_dev.duckdb`, `prod`→`india_market.duckdb`), then
  `realpath`. **No script hardcodes a path and none reads the deploy checkout symlink**
  (a deploy can repoint that symlink at the prod file — which once made a dev run clobber
  prod). `data_worker._live_db()` is a thin call to it.
- **Copy-swap engine** → `swap_writer.copy_swap` only, and the *only caller* is the
  worker (`data_worker.py`). Scripts never call it directly anymore.
- **Triggering** → `trigger_job.py` is the one entrypoint (the CLI twin of the console's
  `POST /api/admin/data/run`): it inserts a `data_runs` row (`trigger=cron`,
  `triggered_by=cron:<name>`, `env=role`, params) and `--wait`s for the worker.
  Cron `.sh` scripts are now thin wrappers that `source cron_lib.sh` (does the one
  role decision + `run_job`) and enqueue — `server_update`, `cron_refresh_financials`,
  `refresh_universe`, `cap_refresh`, `refresh_chunk`, `backfill_splits`, `rescrape_stale`.
  Side-tasks (MotherDuck sync, S3 upload, Slack) stay in the wrapper and run after the
  job, reading the swapped-in DB read-only.
- **Audit** (who/when/output) → the `data_runs` row the worker updates: status,
  `started_at`/`finished_at`, `exit_code`, `host`, `rows_*`, `log_excerpt`. Cron runs and
  console runs are now indistinguishable in the audit except by `trigger`/`triggered_by`,
  and both surface in `/admin/data-ops`. A write job in the **prod** env refuses to enqueue
  without `--confirm-prod-write`.
- **Lock-out of direct writes** → `db_lock.py` is the enforcement. Every direct-writer
  entrypoint (`ingest_company.py`, `batch_ingest.py`, `ingest_bulk.py`) calls
  `acquire_live_write_or_refuse(path)` before opening DuckDB: if `path` is a live analytics/
  docs DB it takes an `fcntl.flock` on `<realpath>.lock` (the same lock `copy_swap` holds for
  its whole copy→write→swap). A second writer is **refused fast** with a "use the queue"
  message pointing at `trigger_job.py` / Admin → Data Ops. This is what stops the
  concurrent-manual-write corruption that took down a prod run. The lock is *advisory* (only
  binds callers that go through the guard); scratch/`.new`/test paths are not live so they take
  no lock; `--force-live-write` is the deliberate (discouraged) override.

---

## Analytics tables (`india_market.duckdb`)

```
india_market.duckdb   (~5,043 companies; ~18.5M price rows; ~100,900 financial rows)
│
├── companies            (~5,043 — ~2,393 NSE + ~2,620 BSE-only)
├── prices               (~18.5M; 1996–present)
├── financials           (~100,900; annual + quarterly)
├── shareholding         quarterly promoter/FII/DII/public %
├── corporate_actions    dividends + splits/bonuses
├── sector_benchmarks    per-sector metric medians
├── fetched_dates        frozen bhavcopy attempt log (legacy)
├── company_betas        index/beta
├── index_metadata / index_constituents / index_prices   index data
├── macro_data           macro indicators
├── guidance             broker/management guidance
└── promoter_stakes      promoter holding detail
```

---

## Schema

### `companies`
| Column | Type | Notes |
|---|---|---|
| `symbol` | PK | NSE ticker, or BSE scrip_id for BSE-only names |
| `company_name` | | |
| `sector` | | |
| `industry` | | |
| `isin` | | |
| `listing_date` | | |
| `exchange` | | `NSE` (or NULL) / `BSE` |
| `bse_code` | | numeric BSE scrip code (BSE rows) |
| `cap_category` | | AMFI Large/Mid/Small (`cap_refresh.py`) |
| `avg_mcap_cr` | ₹ Cr | AMFI 6-month average market cap |

Source: NSE EQUITY_L.csv (`load_companies`) + BSE List-of-Scrips API
(`load_bse_companies.py`); `cap_category`/`avg_mcap_cr` from AMFI.

---

### `prices`
| Column | Type | Notes |
|---|---|---|
| `symbol` | PK (composite) | |
| `date` | PK (composite) | |
| `open` | | |
| `high` | | |
| `low` | | |
| `close` | | |
| `volume` | | |

Coverage: 1996 – present. Bhavcopy archives up to ~Jul 2024; yfinance gap-fill for the rest. Prices are **unadjusted** (splits/bonuses appear as sudden drops).

---

### `financials`
| Column | Type | Notes |
|---|---|---|
| `symbol` | PK (composite) | |
| `period` | PK (composite) | `annual` / `quarterly` |
| `year` | PK (composite) | FY year (e.g. 2024 = FY2024) |
| `quarter` | PK (composite) | `0` = annual, `1–4` = quarterly |
| `revenue` | ₹ Cr | |
| `net_profit` | ₹ Cr | |
| `ebitda` | ₹ Cr | |
| `eps` | ₹/share | |
| `assets` | ₹ Cr | |
| `liabilities` | ₹ Cr | |
| `equity` | ₹ Cr | |
| `debt` | ₹ Cr | |
| `operating_cash_flow` | ₹ Cr | from Screener.in CF table |
| `capital_expenditure` | ₹ Cr | abs(investing CF); positive = outflow |
| `depreciation_amortisation` | ₹ Cr | D&A from P&L |
| `shares_outstanding` | count | computed: net_profit × 1e7 ÷ EPS |
| `cash_equivalents` | ₹ Cr | from Screener.in balance sheet |
| `profit_before_tax` | ₹ Cr | |
| `tax_expense` | ₹ Cr | computed: PBT − PAT |
| `cash_from_financing` | ₹ Cr | negative = outflow |
| `book_value_per_share` | ₹/share | from Screener.in ratios |

Plus these annual valuation columns (also written by the scraper): `operating_profit`,
`ebit`, `equity_capital`, `reserves`, `cwip`, `other_income`, `interest_expense`,
`fixed_assets`, `investments_bs`, `investing_cf`, `net_cash_flow`, `free_cash_flow`,
`dividend_payout_pct`. (34 columns total = 4 PK + 30 data — see `_FIN_COLS` in
`india_market.py`.) **Quarterly rows store only revenue/net_profit/EPS** (Screener
publishes only quarterly P&L); other quarterly columns are NULL.

> `quarter = 0` marks annual records. DuckDB PKs enforce NOT NULL — passing `None` silently drops the insert.

Source: Screener.in scrape (NSE slug or `bse_code`). Coverage: bulk FY2015–present
(median ~12 yrs/company). Upsert mode via `--merge-mode` (default `coalesce`: never
blanks good data; `overwrite` / `append` also available).

---

### `shareholding`
| Column | Type | Notes |
|---|---|---|
| `symbol` | PK (composite) | |
| `quarter_end` | PK (composite) | |
| `promoter_pct` | % | |
| `fii_pct` | % | |
| `dii_pct` | % | |
| `public_pct` | % | |
| `total_shares` | count | |

Source: Screener.in

---

### `corporate_actions`
| Column | Type | Notes |
|---|---|---|
| `symbol` | PK (composite) | |
| `date` | PK (composite) | |
| `action_type` | PK (composite) | e.g. `dividend` |
| `value` | | dividend amount etc. |
| `remarks` | | |

~22,423 dividend records for 1,649 companies. Bonus/split data unreliable (NSE API requires session cookies).

---

### `fetched_dates`
| Column | Notes |
|---|---|
| `date` PK | Tracks which Bhavcopy dates were attempted (prevents re-download) |

---

### `sector_benchmarks`
| Column | Notes |
|---|---|
| `sector` PK (composite) | |
| `metric` PK (composite) | |
| `value` | |
| `updated_date` | |

Metrics: `roe_median`, `pat_margin_median`, `fcf_to_pat_median`, `da_to_revenue_median`, `eff_tax_rate_median`

Recomputed via `python india_market.py --benchmarks` after any financial data update.

---

## Data Sources

| Table | Source |
|---|---|
| `companies` | NSE EQUITY_L.csv |
| `prices` | NSE Bhavcopy archives + yfinance (gap-fill) |
| `financials` | Screener.in (scraped) |
| `shareholding` | Screener.in (scraped) |
| `corporate_actions` | NSE API + Screener.in |

---

## Key Constraints

- **Scrape delay**: 1.2 s between Screener.in requests (rate limiting); bulk re-scrapes
  use `--refresh-chunk` (throttled + `_screener_get` exponential backoff) to avoid IP blocks
- **Pre-FY2015**: No financials — Screener.in only provides ~10 years of history
- **Unadjusted prices**: Splits and bonuses are not price-adjusted
- **`quarter = 0`** must be used (not `None`) for annual records due to DuckDB PK NOT NULL enforcement

---

## Postgres — app data + Data-Ops console

App/transactional data lives in **Postgres (RDS)**, schema owned by **Alembic**
(`era-server/alembic/`, models in `era-server/db/models.py`). Two access patterns
(`era-server/db/engine.py`):

- **`SessionLocal`** → per-env DB (`era_dev` / `era_prod`, by `DB_TARGET`) — user-scoped data.
- **`CacheSessionLocal`** → **always `era_prod`** (the SHARED store) — caches + the
  DQ/Data-Ops tables, so dev and prod read/write one unified set (the analytics DB is
  shared-ish too, so its operational metadata should be).

Table groups:

| Group | Tables |
|---|---|
| Auth | `users` (role: customer/admin/**data_admin**), `otp_codes`, `webauthn_credentials`, `oauth_states` |
| User app | `watchlists`, `watchlist_stocks`, `user_profiles`, `user_search_history`, `user_stock_context`, `era_*` (investor profiles, conversations, snapshots, …), `chat_sessions`/`chat_messages`, `recommendations`, `feedback`, `broker_*`, `waitlist*` |
| Shared caches | `news_summaries`, `news_stock_links`, `news_ingest_log`, `valuation_cache`, `gap_stories`, `macro_*`, `events`/`nse_events`, `era_intel_notes` |
| **Data-Quality** (shared) | `dq_runs` (one row per validation), `dq_issues` (issue lifecycle open→resolved + upload-to-resolve fields) — written by `data_quality.py`, read by `/admin/data-quality` |
| **Data-Ops console** (shared) | `data_runs` (one row per fetch/edit run — cron or manual, dev/prod, status incl. `needs_review`, rows, S3 path, change-log path), `admin_audit` (append-only who-did-what), `changelog_entries` (before/after of every overwrite — browsable index; durable CSV archive in S3 `changelogs/<date>/<run>.csv`) |

### Data-Ops console (admin: `/admin/data-ops`, role `data_admin`)
Monitors every data-fetch run, triggers jobs (whole-universe or filtered by company /
date-range / merge-mode), edits cells, reverts via the change-log, ingests uploaded CSVs
to resolve flagged issues, and supports review-before-apply (`needs_review` → Apply/Reject).
Writes go through the **copy-swap worker** (`era-server/data_worker.py`, pm2
`era-data-worker-{dev,prod}`); destructive ops (overwrite-edit / revert / apply) require a
**step-up token** (`/api/auth/stepup`, 428 challenge). Endpoints in
`era-server/data_ops_route.py` + `data_quality_route.py`, gated by `require_data_admin`.

> Migrations: `dq_runs/dq_issues` = `d4f7c0a2b591`; `data_runs/admin_audit` =
> `f2c9b6a04d18`; `changelog_entries` + DqIssue resolution cols = `a3e8d1c5f742`.
> These live in **era_prod** — apply migrations there for the console to work.
