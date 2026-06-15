# Data-Correctness Program — "fix the data till date, for good"

Standing program plan (approved 2026-06-14). Goal: review **every value in
`india_market.duckdb` for correctness**, fix what's wrong/missing, and keep it correct.
Companion to `DATA_QUALITY_TODO.md` (running task list) and `DB_ARCHITECTURE.md` (schemas).

## Built on existing rails (extend, don't rebuild)
- **Detection** → `data_quality.py` checks → `dq_issues` → `/admin/data-quality`.
- **Scoring/report** → per-stock `stock_completeness` table + `/admin/completeness`.
- **Remediation + audit** → the **Data-Ops console** (`/admin/data-ops`): filtered re-scrape,
  in-portal edit, change-log + revert, upload-to-resolve, **review-before-apply**, copy-swap
  (atomic, no downtime). This is the "fix" surface.

## The 4 pillars
1. **Missing entries → fix.** Per-stock completeness validator + score (all active years; both
   missing-FY-years and null/zero-implausible cells; across financials + price + shareholding;
   dead-date-aware). Classify gaps fixable (re-scrape/cross-source) vs permanent (pre-FY2015,
   delisted, absent from Screener → quarantine). Extend to company metadata, corporate_actions, quarterly.
2. **Derived/consistency validation (root-cause finder).** Internal identities that must hold; a
   violation points at the bad/missing root field → feeds pillar 1. Identities: `assets≈liabilities+equity`,
   `equity≈equity_capital+reserves`, `tax≈PBT−PAT`, `eps≈PAT/shares`, `BVPS≈equity/shares`,
   `FCF≈OCF−capex`, `net_cash≈OCF+ICF+FCF`, `EBIT≈EBITDA−D&A`, `EBITDA≈operating_profit`,
   `PAT≤PBT≤revenue+other_income`, shareholding sum, P/E sanity.
3. **Abnormalities + sync regularity.** Outliers (price moves; financial YoY ×N unit-errors; sign
   errors; duplicates), per-sector z-score/IQR, distribution drift; freshness/coverage; cron cadence
   (overdue alerts off `data_runs`).
4. **Cross-platform reconciliation (ground truth).** Match vs authoritative source per field; flag +
   fix discrepancies. Tiered (large-cap + flagged full; long-tail sampled).

## Decisions (LOCKED)
1. **Sequencing**: internal detection first (pillars 1–3) → remediation workflow → cross-platform
   reconciliation (4) → one-time backfill + ongoing guard.
2. **Fix policy**: null/missing **fills auto-apply** (copy-swap + change-log); **overwrites/corrections
   always review-before-apply**; everything logged + revertible (force-review guard enforces it).
3. **Source-of-truth (per field)**: prices → **yfinance**; financials → **Screener re-scrape** (+
   yfinance fundamentals cross-check); shares_outstanding / market cap → **yfinance**; corporate
   actions → **NSE/BSE**.
4. **Scope + cadence**: one-time full-universe "fix-till-date" backfill **+** ongoing daily guard
   (the daily DQ pass). Dead/delisted validated only to last-active FY, then quarantined.

## Derived-check tolerance model (LOCKED — tolerance = source PRECISION band, not slack)
- **HARD (exact, no tolerance)** — sign/inequality invariants true regardless of rounding:
  `revenue/assets/shares ≥ 0`, `PAT ≤ PBT`, `equity_capital ≤ equity`, `shareholding sum ≤ 100`.
- **TOLERANCE (tight, rounding-only, ±0.5–1%)** — numeric identities where the only gap is ₹Cr/2-dp
  rounding (`equity≈EC+reserves`, `assets≈L+E`, `EBIT≈EBITDA−D&A`). Real errors (unit ×100, ~30% off)
  exceed the band and flag.
- **DEFINITIONAL GAPS → fix, don't tolerate** — `capital_expenditure` is an |investing-CF| proxy
  (fix: scrape true capex); shareholding lacks Govt/Others buckets (sum <100 is legit; fix: capture them).
  These are data-fix items, not permanent tolerances.

## Phasing + status
- **P0 — per-stock completeness validator + score + report.** Tables: `stock_completeness` (Alembic
  `b9c4f7e21a08`). `check_stock_completeness` in `data_quality.py`; `completeness_route.py` API;
  `/admin/completeness` report page. **STATUS: code-complete** (compute + API + page committed, verified
  on the seed fixture incl. dead/never/null/missing-FY edge cases). **Pending dev-box deploy**: apply
  Alembic `b9c4f7e21a08` to era_prod (`CacheSessionLocal`), then run `data_quality.py` once to populate
  the table. (Recompute also runs every DQ pass + via the report page's "Recompute now" → `/dq/recheck`.)
- **P1 — internal correctness battery** (pillar 2 derived/identity + pillar 3 anomaly/sync) →
  `data_issues` store + unified report. No external calls.
- **P2 — remediation workflow**: detected issues → console fix actions (filtered re-scrape / fill /
  edit); auto-fill vs review-overwrite; a fix queue.
- **P3 — cross-platform reconciliation** (pillar 4), tiered.
- **P4 — one-time full-universe "fix-till-date" sweep** → daily guard + alerting locks it in.

> P0→P1 are **detection-only (no market-data writes)**. Remediation (P2) and reconciliation (P4) are
> drilled + discussed before anything writes. Finer specs (exact bands, anomaly thresholds,
> reconciliation tiers, dashboard layout) confirmed at each phase kickoff.
