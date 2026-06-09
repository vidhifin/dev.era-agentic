# Database Architecture — ERA AI

## Engine

| Mode | Engine | Config |
|---|---|---|
| Local | DuckDB (on-disk) | `india_market.duckdb` |
| Cloud | MotherDuck | `india_market_updated_13052026` |

Switched via `DB_MODE=local|online` in `.env`.

---

## Tables

```
india_market.duckdb
│
├── companies           (2,364 rows)
├── prices              (~9.5M rows)
├── financials          (~24,800 rows)
├── shareholding        (~26,400 rows)
├── corporate_actions   (~22,423 rows)
├── fetched_dates
└── sector_benchmarks
```

---

## Schema

### `companies`
| Column | Type | Notes |
|---|---|---|
| `symbol` | PK | NSE ticker |
| `company_name` | | |
| `sector` | | |
| `industry` | | |
| `isin` | | |
| `listing_date` | | |

Source: NSE EQUITY_L.csv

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

> `quarter = 0` marks annual records. DuckDB PKs enforce NOT NULL — passing `None` silently drops the insert.

Source: Screener.in scrape. Coverage: ~2,360 companies, FY2015–present.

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

- **Scrape delay**: 1.2 s between Screener.in requests (rate limiting)
- **Pre-FY2015**: No financials — Screener.in only provides ~10 years of history
- **Unadjusted prices**: Splits and bonuses are not price-adjusted
- **`quarter = 0`** must be used (not `None`) for annual records due to DuckDB PK NOT NULL enforcement
