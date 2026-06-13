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
- [x] **Scraper freeze — ROOT CAUSE FIXED.** Cause: the scraper preferred `/consolidated/` and
      returned on the first page that parsed; companies that stopped reporting consolidated leave a
      STALE consolidated page (COLPAL froze at Mar 2010) while standalone is current. Fix (`7a79686`):
      pick the most-recent source (consolidated vs standalone) by latest year. Validated — COLPAL/
      AUBANK/ALKYLAMINE/3MINDIA now scrape 2015→2026 in isolation.
- [ ] **Re-scrape to apply the fix (scheduled).** First batch re-scrape only moved 13/132 because
      Screener **IP-blocked the box** under burst load ("Network unreachable"). Added exponential
      backoff+jitter `_screener_get` (`903a9e4`). One-shot **`rescrape_stale.sh` scheduled 23:00 UTC**
      (after IP cooldown). *Done when:* COLPAL etc. show FY2025 in the DB and recoverable
      `stale_financials` → ~0. Verify `~/era-dev/rescrape_stale.log`.
- [ ] **Verify splits back-fill** (`backfill_splits.sh`). First run (21:00 UTC) **failed** — a
      rights-entitlement ticker (`SHAH-RE1`) made yfinance `.splits` return `None`, crashing the
      whole loop at ~1750/2368 (1529 rows/905 symbols saved via auto-commit). **Fixed** (None/empty
      guard, `18453a0`) + **re-scheduled 00:30 UTC** (after the 23:00 re-scrape). Now posts a Slack
      summary. Check it completes + MOBAVENUE 5:1 auto-resolves; TECHCON stays for review.
- [x] **Chunked/throttled bulk-refresh mode** (instead of IP rotation, which evades Screener's
      controls). `india_market.py --refresh-chunk` re-scrapes one IP-safe chunk/run (most-behind
      first, attempts-ledger, ~2.5s/req +jitter +`_screener_get` backoff). Recurring nightly
      `refresh_chunk.sh` converges the whole universe to the latest FY over several nights, then
      no-ops. *To schedule on the box:* `30 22 * * * bash /home/ubuntu/era-dev/refresh_chunk.sh`.

### MEDIUM
- [ ] **Triage tax_consistency (14).** Confirm each is a legit one-off (DTA/exceptional) vs a
      scrape error (e.g., TNPL PBT 51 → PAT 248). Consider scraping Screener's **reported tax line**
      for a true PBT−tax=PAT identity check (independent source), not just the rate band.
- [ ] **Triage shareholding_mps (78).** Separate genuine MPS non-compliance from PSU/govt
      exemptions. Optionally **capture Government/Others buckets** so holdings reconcile to 100%.
- [ ] **price_outlier TECHCON (94.8→7.8, −92%).** No split/bonus in yfinance — verify it's a real
      move vs an exchange-only corporate action yfinance missed.

### Coverage / depth (from the "what data / how many years" review)
- We hold a **median 12 yrs/company** (FY2002–FY2026; bulk FY2015+); ~4,074 cos have FY2025.
- [ ] **Deeper history not consumed.** Screener (anonymous) renders only ~10–12 annual columns; the
      **full history since listing (15–25+ yrs)** is behind **Screener login/premium**. Consider an
      authenticated session — also **raises rate limits** (mitigates the IP blocks on bulk re-scrapes).
- [ ] **Quarterly under-consumption.** We store only revenue/net_profit/EPS per quarter; OPM/operating
      profit/etc. on the page aren't captured and quarterly EBITDA is NULL.

### LOW / policy
- [ ] **Stale micro-caps (233, no cap_category).** Genuinely absent from Screener — decide
      quarantine/accept policy or an alternative source; stop them inflating `stale_financials`.
- [ ] **Orphan price rows.** `orphan_symbols` = delisted/renamed tickers with leftover prices.
      Decide whether to purge from `prices`.
- [ ] **FII/DII regulatory caps.** Not enforced (sector-specific). Add a sector→cap table if wanted.
- [ ] **True tax identity check** — scrape an independent tax figure (see tax_consistency above).

### OPS
- [ ] **Merge PR #6 (`development → main`)** at a quiet time (no one-shots mid-write) to make the
      prod-checkout (`~/era-agentic`) scripts **durable** + ship the scraper freeze-fix/backoff/
      chunked mode to prod. Scripts were hot-copied to `~/era-agentic` (Option B), but a future
      prod deploy reverts them until main has them.
- [x] **Slack DQ alerts wired** — `ERA_ALERT_WEBHOOK` → **#era-data-quality** set in box + local
      `.env`. Daily `server_update.sh` DQ pass alerts on ERRORS automatically.
- [x] **Slack summary for EVERY auto data-fetch job** — shared `notify_slack.sh` (reads webhook
      from `.env`) + generic `cron_notify.sh` wrapper. Wired into server_update (daily prices),
      cron_refresh_financials (monthly), refresh_universe (weekly), cap_refresh (semi-annual),
      backfill_splits, refresh_chunk, rescrape_stale, and all 4 era-server python crons (crontab
      rewritten to route through `cron_notify.sh`). Webhook is a secret — gitignored `.env` only.
