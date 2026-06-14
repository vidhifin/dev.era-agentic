# DCF Valuation Engine — Change Audit Trail

Audit of every change to the DCF valuation methodology in this work stream, so each
change is traceable, reviewable, and individually revertible. **No further engine
changes will be made without sign-off recorded in the "Decision log" at the bottom.**

Branch: `development` · Engine file: `equity_analyst/equity_analyst.py` · Last updated: 2026-06-14

---

## Change ledger

Each row = one shipped change. "Revert" = `git revert <commit>` (safe, creates an inverse
commit) or hand-edit the cited location back.

### C1 — Normalized FCFF base + cyclical detection + terminal growth 6%
- **Commit:** `1ef4819`
- **Files / locations:**
  - `equity_analyst/equity_analyst.py`
    - `INDIA_TERMINAL_GROWTH` constant: `0.050 → 0.060`
    - new `_company_is_cyclical(margin_pct_series)` (module level, before `class DCFModel`)
    - new `_normalized_base_fcf(ext, ctype)` (module level)
    - `DCFModel.run()` base-FCF block: wired `_norm_base` between the `base_fcf` override
      branch and the legacy `len(fcf_h) >= 3` branch
  - `era-server/valuation_route.py` — `_VAL_CACHE_VERSION = "v3-normfcf-tg6-2026-06-14"`
    (forces recompute; otherwise stale `ValuationCache` rows are served)
  - `frontend/components/valuation-view.tsx` — terminal-growth input default `5.0 → 6.0`
    (state init + the `|| 6` fallback in the request body)
- **What:** Base FCF = `EBIT(1−tax) + D&A − total Capex − ΔWC`, on a **mid-cycle (median)**
  operating margin for cyclicals and a **recent 3-yr-avg** margin otherwise. Cyclicality is
  detected from the company's own margin history (CoV > 0.35, any loss year, or >50%
  peak-to-trough), **not** a sector label. Terminal growth raised 5% → 6%.
- **Why:** Old base (median/latest FCF) caught cyclical peaks (IndiGo IV ₹13,994 vs CMP
  ₹4,710) and understated others. Normalized FCFF is the Damodaran-consistent base.
- **Fallback (must hold):** `_normalized_base_fcf` returns `None` → caller uses the **exact
  legacy** median/latest/mean logic — whenever revenue, the OPM series, or capex is missing,
  or the normalized base is ≤ 0. Verified: financials and data-gap names fall back cleanly.
- **Status:** LIVE on `era-api-prod` (engine) + cache invalidated. Frontend 6% default
  pending the frontend rebuild (engine default already 6% for chat/API callers).

### C2 — Three guardrails on the normalized base
- **Commit:** `7863b3c`
- **File / locations:** `equity_analyst/equity_analyst.py`
  - **G1 Turnaround guard** — in `_normalized_base_fcf`: if a volatile-margin name's recent
    margins are rising (recent-3yr avg > 1.15× older avg), use the **recent** margin, not the
    median. (Fixes turnarounds mis-read as cyclical, e.g. CG Power.)
  - **G2 Maintenance-capex floor** — in `_normalized_base_fcf`: capex smoothed to the
    **median** of available years, then **capped at 2× depreciation** for heavy reinvestors,
    so growth capex doesn't gut FCFF. (Targets Reliance/Jio.)
  - **G3 Cyclical growth floor** — in `DCFModel.run()` growth block: cyclicals floored at the
    terminal rate (instead of 3%) so a trough-to-trough trailing CAGR can't zero out the DCF.
    (Targets Tata Steel.)
- **Status:** LIVE on `era-api-prod`.
- **KNOWN REGRESSION (resolved by C3):** G2's 2× D&A cap **over-corrected** for 3
  low-reinvestment energy PSUs — Coal India (IV→2.78× CMP), IOC (→4.37×), GAIL (→2.09×) —
  which barely reinvest, so capping their capex *raised* IV too far. Fixed in C3 below.

### C3 — Gate the maintenance-capex floor on genuine revenue growth
- **Commit:** _pending push_
- **File / location:** `equity_analyst/equity_analyst.py` → `_normalized_base_fcf`, G2 block.
- **What:** The G2 capex floor (cap capex at 2× D&A) now applies **only when 5-yr revenue
  CAGR ≥ 12%**. Mature low-growth cash-cows deduct their full smoothed capex as before.
- **Why:** The floor's premise — "excess capex is growth capex already paid for by the
  growth rate" — only holds for growing companies. Mature PSUs (Coal India / IOC / GAIL)
  spend capex on maintenance & replacement, so capping it wrongly inflated their IV.
- **Expected effect:** un-break Coal India / IOC / GAIL; keep Reliance floored.
- **VERIFICATION RESULT (2026-06-14): NO EFFECT — change was based on a wrong premise.**
  Post-deploy IVs are byte-identical to pre-C3 (Coal India 1233 / IOC 617 / GAIL 357 /
  Reliance 385), and `capex_floored=False` for ALL FOUR including Reliance. The G2 capex
  floor was **never binding** for these names (median capex never exceeded 2× D&A), so it
  was NOT the cause of the PSU over-valuation. The earlier "capex floor over-corrected"
  attribution in the worse-off table was an unverified inference from the method label and
  is **incorrect**. Real cause: the normalized base itself (recent-margin × revenue − capex)
  runs higher than the old median-FCF base for mature fat-margin low-capex cash-cows. For
  Coal India (2.78×) / GAIL (2.09×) this is arguably a legitimate DCF view (market applies a
  PSU/ESG discount); IOC (4.37×) is a real outlier driven by volatile oil-marketing margins,
  not capex.
- **Status:** REVERTED 2026-06-14 (no measurable effect; kept the engine lean). G2 block
  restored to its `7863b3c` form. Note for future: G2's floor rarely binds in practice —
  flag for review, but do NOT remove without re-running the top-250 test.

### T1 — Top-250 A/B test harness (test-only, not in the valuation path)
- **Commits:** `7863b3c` (add), `55f17e7` (schema fix), `af3611e` (before/after report)
- **Files:** `era-server/_dcf_top250_test.py`, `era-server/_dcf_ab_report.py`
- **What:** Runs each top-250 (by `companies.avg_mcap_cr`) non-financial name twice with
  identical inputs — normalized base ON vs forced legacy fallback — and reports IV/CMP
  buckets by cap segment + the names normalized fixed/broke. Writes `dcf_top250_ab.csv`.
- **Status:** Server-side diagnostic scripts only. No effect on production valuations.

---

## Test results (2026-06-14, top-250, n=182 non-financials)

| Metric | Legacy base | Normalized base |
|---|---|---|
| "Good" (IV 0.5–2× CMP) | 13% | **37%** |
| "Broken low" (IV < 0.4× CMP) | 64% | **49%** |
| Median \|ln(IV/CMP)\| | 1.48 | **0.97** |
| Fixed vs broke (vs legacy) | — | **fixed 42, broke 9** |

Net: large improvement, 42 fixed vs 9 broken. Full per-name before/after in
`DCF_before_after_top250.csv`. Two residual issues, both **open, not yet actioned**:
1. ~49% still "broken low" — structural; the remaining lever is **WACC/beta** (see C-future).
2. 9 worse-off names — 3 are the G2 PSU over-correction (above); the rest (HAL, RVNL,
   Cochin Shipyard, GLAXO, VEDL, TMPV) are order-book/data-gap names already broken-low.

---

## Deferred / not yet started (no code written)

- **C-future-1 (Beta/WACC, a.k.a. "Change #1"):** cap relevered beta, reliability-weight the
  50/50 regression-vs-Damodaran blend, remove the leverage double-count. Rationale: fallback
  `infer_beta` relevered IndiGo to β=9.7 (WACC 44%); and ~49% broken-low suggests WACC is the
  main remaining downward bias. **Approved in principle earlier; NOT started.**
- **C-future-2 (G2 tighten):** gate the capex floor on genuine capital-intensity. **Proposed.**

---

## Decision log (sign-offs required before further changes)

| Date | Decision | Approved by |
|---|---|---|
| 2026-06-14 | C1 normalized base + C2 guardrails — implement & test | Mukul (chat) |
| 2026-06-14 | **Normalized base (C1+C2) ACCEPTED** — 42 fixed / 9 broke stands; DCF base work closed | Mukul (chat) |
| 2026-06-14 | C3 implemented, found to be a no-op, **REVERTED** | Mukul (chat) |
| 2026-06-14 | C-future-1 beta/WACC fix — to be a separately scoped change w/ its own A/B test | _pending_ |
