# Query Builder Module

Natural-language stock screener for Indian markets — part of the BharatWealth / Stock News Impact Analysis Dashboard.

## What it does

Type plain English like *"ROCE above 20% and revenue CAGR above 15% for 5 years and debt to equity below 0.5"* and get a filtered, sorted list of matching stocks. No query syntax to learn.

Key features beyond Screener.in:
- Natural language input with autocomplete (no Boolean syntax required)
- 20+ Indian market metrics: ROCE, ROE, PAT CAGR, Graham Number, FCF Yield, etc.
- Historical periods: TTM, 3Y/5Y/7Y/10Y CAGR, 5-year averages, consistency flags
- Complex formulas: "price ≤ minimum of TTM EPS × 20 and 7-year average EPS × 25"
- AI Refine button (Claude API) to improve queries conversationally
- Saved query library with localStorage persistence
- CSV / Excel export
- Colour-coded results (green/amber/red) by metric health

---

## Folder structure

```
query-builder/
├── index.html                    ← Standalone demo (no build needed)
├── schema.sql                    ← PostgreSQL schema
├── test-cases.md                 ← 10 complex test queries
├── README.md                     ← This file
└── nextjs/
    ├── app/
    │   └── query-builder/
    │       └── page.jsx          ← Next.js App Router page
    ├── components/
    │   ├── QueryBuilder.jsx      ← Main orchestrator
    │   ├── NLQueryInput.jsx      ← Input + autocomplete + AI Refine
    │   ├── ResultsTable.jsx      ← Sortable, paginated results grid
    │   ├── QueryExplainer.jsx    ← Visual filter chips + SQL viewer
    │   └── SavedQueries.jsx      ← Sidebar: templates + saved queries
    ├── api/
    │   └── query-builder/
    │       ├── parse-nl.js       ← POST: NL text → structured query + SQL
    │       └── execute-query.js  ← POST: structured query → results (with mock fallback)
    └── lib/
        ├── queryParser.js        ← NL parsing engine + LLM integration
        └── db.js                 ← PostgreSQL pool (singleton)
```

---

## Integration steps

### 1 — Copy files into your Next.js project

```bash
# From your BharatWealth Next.js root:
cp -r query-builder/nextjs/app/query-builder   app/
cp -r query-builder/nextjs/components           components/
cp -r query-builder/nextjs/api/query-builder    pages/api/   # or app/api/ for App Router
cp -r query-builder/nextjs/lib/{queryParser,db}.js  lib/
```

### 2 — Install dependencies

```bash
npm install pg uuid
```

### 3 — Set environment variables

Add to `.env.local`:

```env
# PostgreSQL (required for live data; skip for mock mode)
DATABASE_URL=postgresql://user:password@localhost:5432/bharatwealth
DB_SSL=false

# Claude API (optional — enables AI Refine and LLM query parsing)
ANTHROPIC_API_KEY=sk-ant-...
```

### 4 — Set up the database

```bash
psql $DATABASE_URL < query-builder/schema.sql
```

The schema creates:
- `companies` — master list of listed companies
- `financials_annual` — 10 years of P&L, balance sheet, cash flow
- `financials_quarterly` — quarterly results
- `financial_ratios` — pre-computed ratios and CAGR values
- `market_data` — intraday price and valuation multiples
- `mv_stock_screener` — materialised view joining all of the above (what queries run against)
- `query_templates` — saved query library (server-side)
- `query_logs` — analytics

### 5 — Seed data

Populate via your data pipeline. Recommended sources:
- **Screener.in Export API** — P&L, balance sheet, ratios
- **NSE/BSE Corporate Filings** — quarterly results
- **Yahoo Finance / Alpha Vantage** — market data

Refresh the materialised view after each update:

```sql
REFRESH MATERIALIZED VIEW CONCURRENTLY mv_stock_screener;
```

### 6 — Development without a database

The `execute-query.js` API has a built-in mock dataset of 10 stocks active when `NODE_ENV=development` and `DATABASE_URL` is not set. The `index.html` standalone file has 47 stocks built-in and works with zero setup.

### 7 — Add to navigation

In your existing dashboard nav, add a link:

```jsx
<Link href="/query-builder">🔍 Query Builder</Link>
```

---

## API reference

### `POST /api/query-builder/parse-nl`

Converts natural language to a structured query and SQL.

**Request:**
```json
{
  "query": "ROCE above 20% and revenue CAGR above 15% for 5 years",
  "useLLM": false
}
```

**Response:**
```json
{
  "structured": {
    "filters": [
      { "metric": "roce", "op": "gt", "value": 0.20, "label": "ROCE > 20%" },
      { "metric": "rev_cagr_5y", "op": "gt", "value": 0.15, "label": "Revenue CAGR 5Y > 15%" }
    ],
    "sort": { "metric": "market_cap_cr", "dir": "desc" },
    "limit": 50,
    "explain": "Showing 50 stocks where ROCE > 20%, Revenue CAGR 5Y > 15%, sorted by Market Cap (highest first).",
    "confidence": "high"
  },
  "sql": "SELECT ticker, name ... FROM mv_stock_screener WHERE roce > $1 AND rev_cagr_5y > $2 ORDER BY market_cap_cr DESC LIMIT 50",
  "params": [0.20, 0.15]
}
```

Set `useLLM: true` to fall back to Claude for ambiguous queries (requires `ANTHROPIC_API_KEY`).

---

### `POST /api/query-builder/execute-query`

Runs the structured query against the database.

**Request:**
```json
{
  "structured": { ... },
  "page": 1,
  "pageSize": 50
}
```

**Response:**
```json
{
  "results": [ { "ticker": "TCS", "name": "Tata Consultancy", "roce": 0.621, ... } ],
  "total": 18,
  "page": 1,
  "pageSize": 50,
  "execMs": 12
}
```

---

## Supported metrics

| Natural Language | DB Column | Unit |
|---|---|---|
| ROCE / Return on Capital Employed | `roce` | % (decimal) |
| ROE / Return on Equity | `roe` | % (decimal) |
| Operating Margin / OPM | `opm` | % (decimal) |
| Net Margin / NPM | `npm` | % (decimal) |
| Revenue CAGR (3Y/5Y/7Y/10Y) | `rev_cagr_Xy` | % (decimal) |
| PAT CAGR (3Y/5Y/7Y/10Y) | `pat_cagr_Xy` | % (decimal) |
| Debt to Equity / D/E | `de_ratio` | ratio |
| P/E Ratio | `pe` | ratio |
| P/B Ratio | `pb` | ratio |
| EV/EBITDA | `ev_ebitda` | ratio |
| Dividend Yield | `dividend_yield` | % (decimal) |
| Payout Ratio | `payout_ratio` | % (decimal) |
| FCF Yield | `fcf_yield` | % (decimal) |
| FCF Margin | `fcf_margin` | % (decimal) |
| Market Cap | `market_cap_cr` | ₹ Crore |
| Price / CMP | `cmp` | ₹ |
| Graham Number | `graham_number` | ₹ |
| EPS (TTM) | `ttm_eps` | ₹ |
| Revenue (TTM) | `ttm_revenue_cr` | ₹ Crore |
| Interest Coverage | `interest_coverage` | ratio |
| Current Ratio | `current_ratio` | ratio |

Boolean flags: `zero_debt`, `profit_consistent_5y`, `roce_gt20_5y`, `nifty50`, `nifty500`

---

## Customisation

**Add a new metric:**
1. Add to `financial_ratios` table (schema.sql) and compute it in your data pipeline
2. Add to `mv_stock_screener` materialised view
3. Add alias to `METRIC_ALIASES` in `lib/queryParser.js`
4. Add column definition to `ALL_COLUMNS` in `components/ResultsTable.jsx`

**Change the LLM model:**  
Edit the `model` field in `parseviaLLM()` and `refineQuery()` in `lib/queryParser.js`.

**Add a new query template:**  
Insert a row into `query_templates` with `is_public = true`, or add to the `SYSTEM_QUERIES` array in `components/SavedQueries.jsx`.
