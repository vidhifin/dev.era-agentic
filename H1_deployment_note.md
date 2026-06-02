# H1 — Valuation blend fix (sector-aware, reliability-weighted)

**Date:** 2 Jun 2026 · **Commits:** `36f4c83` → `bbc0c94` → `5a9aa45` (branch `main`)

## The problem (code-review finding H1)
ERA runs several valuation models per company, each producing an intrinsic value (IV).
The old `generate_explanation` blended them with a **simple equal-weight mean + majority
vote**. A single off-model IV (e.g. a trailing P/E on a cyclical, or a low-payout DDM)
dragged the headline value and verdict — "one outlier spoils the broth".

## The fix
A **sector-aware, reliability-weighted blend** that takes the IVs the engine already
produced and combines them with a **weighted median** (robust to outliers), keeping only
the models that fit the company's sector.

### Backend
- **`equity_analyst/model_weight_resolver.py`** (new) — pure-Python, no DB.
  - `SECTOR_MODEL_WEIGHTS`: 24 NSE sectors × the models that apply (weights sum to 1).
    Models that don't fit a sector are simply absent (= 0 weight, e.g. P/E for Metals).
  - `resolve_blend(results, nse_sector, ctype, payout_pct)` →
    `central` (weighted median), `low/high`, `band_low/band_high` (displayed range,
    ignores <15%-weight legs), `weights`, `models_used`, `models_dropped`, `dropped_detail`.
  - Three runtime rules: **DDM-if-payer** (drop DDM when payout known & <15%),
    **SOTP company-level overlay** (when a valid SOTP IV exists), and
    **drop-&-renormalise** (a model that didn't run has its weight redistributed).
  - `verdict_from(central, price)` → UNDERVALUED / FAIRLY PRICED / OVERVALUED (±12% band).
  - Self-test: `python3 equity_analyst/model_weight_resolver.py` → must print `ALL TESTS PASSED`.
- **`equity_analyst/equity_analyst.py`** — `generate_explanation` calls `resolve_blend`,
  uses the tightened band for the displayed range, and emits a `blend` map
  (`{method: {in_blend, reason}}`) for the UI. Falls back to the legacy mean if the
  resolver yields no central value. Also added the NSE-sector→ctype classifier.
- **`era-server/valuation_route.py`** — adds `"blend"` to the API response (both the
  sync and streaming builders); passes `nse_sector` from `company_info.sector`.

### Frontend (`stock_analyzer.html`)
- The model table is split into **"How we valued this company"** (the methods that set
  the fair value) and a greyed **"Also calculated — set aside for this type of company"**
  group, each set-aside method showing a plain-English reason. No weights/percentages shown.
- The displayed IV band uses the tightened range, so a small-weight leg (e.g. a bank's DDM)
  no longer sets the headline floor.
- The yellow note is dynamic (reflects the real method mix) instead of a hardcoded line.
- **Both** renderers were updated: the `/api/valuation` fetch path **and** the streaming
  `_renderFullValuation` path (the live one).
- **`era-server/main.py`** — HTML now served `Cache-Control: no-cache` so deploys are
  visible immediately (was `max-age=300`, which hid frontend changes for 5 minutes).

## Verified behaviour
- **HDFC Bank** — P/B + Bank FCFE + DDM all kept (valid for a bank); headline band
  tightened from ₹223–₹535 to **₹461–₹535** (DDM no longer sets the floor).
- **Tata Steel** — trailing **P/E excluded** (greyed, "not used"); verdict driven by
  EV/EBITDA + EV/EBIT; band ₹151–₹380.

## Tunables (in `model_weight_resolver.py`)
`DDM_PAYOUT_MIN=15.0` · `SOTP_W_HOLDCO=0.55` · `SOTP_W_OPCO=0.30` · `FAIR_BAND=0.12`
· `BAND_WEIGHT_MIN=0.15`

## Known follow-ups (handled gracefully today via drop-&-renormalise)
- No P/EV (embedded-value) model for **Insurance** — its weight redistributes for now.
- No generic P/B multiple for cyclicals/utilities.

## Rollback
`git revert 5a9aa45 bbc0c94 36f4c83` (or `git checkout <prev> -- <file>`), then on the
server `git pull` + `pm2 restart era-api`. The resolver import is wrapped in try/except,
so even partial reverts fall back to the legacy mean rather than erroring.

## Deploy model (for next time)
Edit on the SSD clone → `git push` from the Mac (server key is read-only) → server
`git pull` + `pm2 restart era-api`. SSD, server, and GitHub are kept in sync on `main`;
no stash/pop needed as long as edits happen only on the SSD.
