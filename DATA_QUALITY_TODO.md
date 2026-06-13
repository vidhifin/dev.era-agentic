# Data-Quality TODO — source of truth for outstanding data-accuracy work

**Data accuracy is the #1 priority.** This file is the running checklist. The live
signal is the admin **Data-Quality panel** (`/admin/data-quality`, fed by
`data_quality.py`). Update this file as items close; the panel shows current state.

Reminder: `india_market.duckdb` is **shared** by dev+prod (symlink), so data writes
land on prod immediately; only check **code**/panel needs a `development→main` promote.

---

## ✅ Done (2026-06-13 review)
- **tax_consistency** recalibrated — accept negative tax; flag only material (PBT≥₹50cr)
  implausible rates. 172 false-positives → 14 real verify-cases.
- **shareholding** — stopped flagging sum<100 (legit; Govt/Others not stored); flag sum>100
  + new `shareholding_mps` (promoter>75% / public<25%).
- **price_outlier** — orphans excluded (10→2); `orphan_symbols` INFO added; split/bonus
  suppression wired.
- **bs_identity** — fixed 65 rows (`equity = equity_capital + reserves`). Now 0.
- **splits/bonuses ingestion** built (`--splits`, 2 layers); historical back-fill **scheduled
  21:00 UTC 2026-06-13** (one-shot `backfill_splits.sh`).

---

## 🔴 OPEN — must complete

### HIGH
- [ ] **Scraper freeze (stale financials).** Re-scrape leaves some companies stuck at old
      annual years despite a "successful" fetch (fail=0): **COLPAL→2010, AUBANK→2017,
      ALKYLAMINE→2020**; and even advanced ones (3MINDIA, AAVAS) cap at **FY2024, not FY2025**.
      Root-cause the per-symbol Screener slug/page/parse (and why FY2025 columns aren't captured).
      *Done when:* COLPAL/AUBANK show latest FY2025 and `stale_financials` (recoverable, has
      cap_category) → ~0. ~128 recoverable still affected; 233 no-cap micro-caps are separate (below).
- [ ] **Verify tonight's splits back-fill.** Check `~/era-dev/backfill_splits.log`; confirm
      `corporate_actions` populated and `price_outlier` suppresses split-driven drops
      (MOBAVENUE 5:1 should auto-resolve). TECHCON (no yfinance split) stays for manual review.

### MEDIUM
- [ ] **Triage tax_consistency (14).** Confirm each is a legit one-off (DTA/exceptional) vs a
      scrape error (e.g., TNPL PBT 51 → PAT 248). Consider scraping Screener's **reported tax line**
      for a true PBT−tax=PAT identity check (independent source), not just the rate band.
- [ ] **Triage shareholding_mps (78).** Separate genuine MPS non-compliance from PSU/govt
      exemptions. Optionally **capture Government/Others buckets** so holdings reconcile to 100%.
- [ ] **price_outlier TECHCON (94.8→7.8, −92%).** No split/bonus in yfinance — verify it's a real
      move vs an exchange-only corporate action yfinance missed.

### LOW / policy
- [ ] **Stale micro-caps (233, no cap_category).** Genuinely absent from Screener — decide
      quarantine/accept policy or an alternative source; stop them inflating `stale_financials`.
- [ ] **Orphan price rows.** `orphan_symbols` = delisted/renamed tickers with leftover prices.
      Decide whether to purge from `prices`.
- [ ] **FII/DII regulatory caps.** Not enforced (sector-specific). Add a sector→cap table if wanted.
- [ ] **True tax identity check** — scrape an independent tax figure (see tax_consistency above).

### OPS
- [ ] **Promote `development → main`** so the recalibrated checks + panel reach the prod API
      (data already shared). Prefer a PR (branch protection blocked on the free plan).
- [ ] **Set `ERA_ALERT_WEBHOOK`** on the box for Slack DQ alerts (email already works; admin =
      `vipin@fintervue.com` in era_prod).
