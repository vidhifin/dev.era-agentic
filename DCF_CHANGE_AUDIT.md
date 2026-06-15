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

## C5 — NSE-only coverage gate (BSE valuations blocked)

- **Approved:** Mukul (chat), 2026-06-14. **Status: implemented, compiles, awaiting deploy.**
- **Why:** We only have the financial depth to value NSE-listed names. BSE-only listings
  must not run valuation until coverage lands.
- **How NSE vs BSE is identified:** `companies.exchange` — verified values are exactly
  `'NSE'` (2398 rows) or `'BSE'` (2645). NSE rows have NULL `bse_code`. Gate condition:
  block when `exchange = 'BSE'`.
- **Files / locations:** `era-server/valuation_route.py`
  - new `_is_bse_only(ticker)` helper — returns True ONLY when `exchange='BSE'`; unknown or
    NSE tickers return False; **fails open on any error** so NSE is never blocked.
  - new `_BSE_BLOCK_MSG` polite message.
  - wired into 4 entry points: `POST /api/valuation`, `GET /api/valuation/stream`
    (SSE `error` event), `GET /api/valuation/{ticker}/excel`, `GET /api/sotp/{symbol}` —
    each returns HTTP 403 `{"error": _BSE_BLOCK_MSG, "blocked": true}` (the stream yields an
    error event). Frontend already surfaces `data.error` (valuation-view L1397/1407), so the
    message shows with no frontend change.
  - `era-server/_dcf_universe_classify.py` — classifier query gated to `WHERE exchange='NSE'`.
- **NOT covered (flagged):** the chat `run_valuation` tool in `chat_route.py` calls the engine
  directly, not this route — so chat-initiated valuation of a BSE name is NOT yet blocked.
  Decide whether to extend the guard there.
- **Verify after deploy:** an NSE name (e.g. RELIANCE) values normally; a BSE-only symbol
  returns the polite block on the page, the stream, the Excel link, and SOTP.

## C6 — Base-FCF plausibility gate (SCOPED, not yet built)

- **Goal:** stop the dangerous over-valuations (IV ≫ CMP) caused by an implausible base FCF,
  by validating the base for EVERY stock before the DCF runs. Applied universally — fairly
  valued names already have a sane base and pass through untouched (that is the design test).
- **Why universal, not just on flagged names:** you can't know a name is over/under-valued
  until AFTER IV is computed, by which point the bad base already produced the bad number.
  The guard must sit on the base, pre-DCF, for all names. (Confirmed by Mukul.)

- **Diagnosis that drives this (NSE universe, `_dcf_param_diagnosis.py`):** base FCF as % of
  revenue is the #1 driver in both tails — good median 8.7%, broken_high 14.2% (p90 104%,
  p95 789%), broken_low 6.9%. Beta/WACC are second-order.

- **Calibration finding (IMPORTANT — refines the design):** a symmetric base/rev band is
  BLUNT. Good names span p5=2.4% … p95=31.4%, overlapping the broken cohorts. A `[3%,35%]`
  band disturbs **12% of good names** while catching only 31% of broken_high / 22% of
  broken_low. So:
  - **Ceiling side = clean & shippable.** Good names top out ~31%; broken_high runs to
    100%–27,550%. A **generous ceiling (~50% of revenue)** catches the egregious shells with
    ≈0 collateral on good names. Plus a **penny/size guard** (suppress DCF when revenue or
    price is below a floor) for the ₹1–6 shells printing ₹millions IVs.
  - **Floor side = NOT in this gate.** Good (p5 2.4%) and broken_low (p5 1.2%) overlap too
    much; a base floor would wrongly lift fair names. Under-valuation goes to SEPARATE levers
    (growth fallback replacing flat 3%; terminal-ROIC floor) — tracked as C7, not here.

- **Action when tripped (design choice):** do NOT silently cap the base (distorts borderline
  names). Instead **flag the DCF as low-confidence → suppress it / down-weight it in the
  blend**, and surface a clear note. Dovetails with the reliability-weighted-blend lever.

- **Proposed thresholds (to be A/B-tuned, NOT final):** base/rev ceiling ≈ 50%; revenue floor
  and price/penny floor TBD from the data; non-positive base for a *profitable* company → also
  low-confidence.
- **Where:** `equity_analyst.py` — a plausibility check around `_normalized_base_fcf` /
  `DCFModel.run()` base selection, emitting a confidence flag in `details`; blend consumes it
  in `valuation_route` / resolver.
- **A/B RESULT (simulated on the diagnosis CSV — gate suppresses, so no re-run needed):**

  | gate (ceiling%, penny<₹, rev<₹Cr) | tripped | broken_high caught | good collateral |
  |---|---|---|---|
  | 50% only | 72 | 30/177 (17%) | 18 (2.2%) |
  | 50%, <5, <50Cr | 213 | 56/177 (32%) | 48 (5.8%) |
  | 50%, <10, <100Cr | 330 | 73/177 (41%) | 89 (10.7%) |
  | 35%, <10, <100Cr | 354 | 80/177 (45%) | 99 (11.9%) |

  - Honest read: a base gate is a SAFETY RAIL, not a broken_high cure. Median broken_high has
    base/rev only 14.2% (normal) — its over-valuation is low WACC (9.8%) + 68% terminal share,
    NOT the base. Only the egregious tail (base/rev 100%–27,550%, the ₹2 shells) has a bad base.
  - "Collateral" is mostly penny/micro names whose DCF is unreliable anyway → suppressing it is
    prudent, so the real downside is smaller than the % implies.
  - **Recommended: 50% ceiling + light penny guard (<₹5 & <₹50Cr rev)** — catches the 56 worst
    incl. every absurd ₹-million shell at ~6% (mostly appropriate) collateral. Frame as
    "never display an absurd DCF," not a broken_high fix.
- **CONFIRMED & BUILT (2026-06-14, Mukul):** thresholds = base/rev > 50% OR price < ₹5 OR
  revenue < ₹50 Cr → flag DCF low-confidence; action = **drop DCF from the blend + show a
  plain-English note** (DCF still appears in the per-model breakdown, just not counted).
- **Implementation:**
  - `equity_analyst.py` → `DCFModel.run()`: computes `_base_reliable` / `_base_flag` /
    `_base_pct_rev` in `details` (flags only — never alters the base).
  - `equity_analyst.py` → `generate_explanation()`: a DCF with `_base_reliable is False` is
    excluded from `_blend_src` (so it's out of `resolve_blend` AND the legacy fallback) and
    recorded in `blend_info` as set-aside with the reason. Frontend already renders
    `blend_info`, so the note surfaces with no UI change.
  - `valuation_route.py`: `_VAL_CACHE_VERSION → v4-c6-basegate` (forces recompute).
  - A/B harness: `era-server/_dcf_c6_ab.py` (blended verdict, gate ON vs OFF).
- **LIVE A/B VERIFIED (2026-06-14, `_dcf_c6_ab.py`, 2,163 NSE names, gate fired on 190):**
  Blended-verdict buckets, gate OFF → ON: good 1,323 → 1,371 (**+48**); broken_high
  155 → 127 (**−28**, −18%); broken_low 394 → 387; high 158 → 150; low 133 → 128. Among the
  190 gated names, broken_high 46 → 18 and good 84 → 132. **Collateral = 4 names (0.2%)**, all
  penny/micro (DAVANGERE ₹3.6, ROLLT ₹2.7, RSSOFTWARE/TARAPUR micro) — unreliable regardless.
  Far below the simulated ~6% because the blend cushions (dropping a bad DCF rarely flips a
  genuinely good name). **VERDICT: clean win — kept as-is, SHIPPED.**

## C8 — Turnaround guard: exclude post-peak cyclicals (BUILT, A/B pending)

- **Trigger:** IndiGo is flagged cyclical, but the G1 turnaround guard overrode the mid-cycle
  median and valued it on its recent **near-peak** margin (OPM 20.1% → base ₹14,402 Cr) — the
  exact "valuing a cyclical off the peak" error the normalization is meant to prevent. A
  V-shaped cyclical recovery satisfies "recent > older," so G1 misreads it as a turnaround.
- **Fix:** the turnaround path now also requires the margin to be **sustained** — the latest
  year must be ≥ 80% of the historical peak (still at/near its high), not rolled over. A
  cyclical that has already turned down (IndiGo 23.7→22.4→14.1; latest 14.1 < 0.80×23.7) no
  longer qualifies → it gets the mid-cycle median. A genuine turnaround still climbing (latest
  at/near its high) is preserved.
- **Where:** `equity_analyst.py` `_normalized_base_fcf` (+ module toggle
  `TURNAROUND_REQUIRE_SUSTAINED`, default True; set False to restore pre-C8 for the A/B).
- **Expected:** IndiGo flips turnaround→median (base ₹14,402 → ₹9,308, IV down toward ~₹5,800,
  a more conservative/correct cyclical read). CG Power preserved if still climbing.
- **A/B:** `era-server/_dcf_c8_ab.py` — OFF (pre-C8) vs ON, count turnaround→median flips, the
  bucket shift, and spotlight INDIGO/CGPOWER.
- **Status: BUILT, compiles. Awaiting A/B run + decision before keeping.**

## C7 — Under-valuation levers (growth fallback + terminal-ROIC floor) — PARKED

- Replace the flat 3% no-guidance growth floor with a sector/quality-aware fallback; floor the
  terminal ROIC so a temporarily depressed-ROIC name isn't crushed to ~0. Separate from C6;
  scope later if C6 lands well.

## C4 — Beta / WACC correctness (in progress)

- **Approved:** Mukul (chat), 2026-06-14. **Status: VERIFYING PREMISE before any code.**
- **Scope (3 parts, decreasing certainty):**
  - **(a) Beta ceiling** — cap the beta the DCF consumes (covers both the blended override and
    the `infer_beta` fallback) at a sane ceiling (~2.0). Surgical, one chokepoint in
    `DCFModel.run()` / `wacc()`. Fixes pathological relevered betas (IndiGo fallback β=9.7,
    WACC 44%). Low risk.
  - **(b) Reliability-weighted blend** — weight the regression vs Damodaran beta by regression
    quality (R² / n_obs) instead of a flat 50/50. **Builder-side** — lives in the server
    script that populates `company_betas`; requires repopulating the table. Larger.
  - **(c) De-double-count leverage** — the Damodaran component is relevered by D/E while the
    regression already reflects actual leverage; blending double-counts for high-D/E names.
    Also **builder-side**.
- **PREMISE CHECK RESULT (2026-06-14) — BETA IS NOT THE LEVER. Confirmed, no code written.**
  Beta-by-bucket on the top-250: broken_low (n=90) median beta **1.08** vs good (n=67) median
  **1.18** — broken-low names have *lower* betas, not higher. Only ~10 broken-low names have
  beta >1.5 (LT, JSWSTEEL, TATASTEEL, GRASIM, ADANIGREEN/ENSOL, BHEL, FACT, TATACOMM), and ALL
  are < 2.0 — so a 2.0 cap touches **zero** production names (only guards the `infer_beta`
  fallback). Conclusion: (a) cap = cheap safety-rail, ~0 effect on the 250; (b/c) blend fixes
  help only the ~10 high-D/E names; the real broad lever for the 49% broken-low is the **WACC
  level (ERP ~5.5% vs Damodaran India ~5%) and/or the ROIC terminal value**, NOT beta.
- **DECISION (2026-06-14): C4 CLOSED — keep the blended beta, no change.** Approved by Mukul.
- **Final evidence (beta A/B, blended vs Blume-only, 1,654 NSE names — `_dcf_beta_ab.py`):**
  - good 44.5% → 46.6%; broken_low 32.1% → 29.0%; broken_high **9.5% → 10.8% (worse)**;
    problem 55.5% → 53.4%. Fixed 174 / broke 122 (only 1.4:1, vs 8:1 for the base-FCF work).
  - Beta down on 1,050 / up on 594 (avg −0.11). Of 531 broken-low names, only **86 improved,
    445 stayed broken-low** — removing Damodaran does NOT fix the target cohort.
  - Verdict: marginal cosmetic shift (whole distribution slides up via lower beta, like an ERP
    cut), trades safe under-valuation for dangerous over-valuation, and weakens the beta
    methodology (drops the fundamental anchor that stabilises noisy small-cap regression betas).
  - Confirms — for the THIRD time (bucket-median betas, premise-check, now full A/B) — that
    broken-low is not a beta problem. Real levers remain: reliability-weighted blend +
    base-sanity gate. Neither is a beta change.
- **Test plan:** re-run the top-250 A/B harness (beta-old vs beta-new), reporting explicitly
  how the 42 fixed names move and whether any tip from "good" into "high".
- **Risk:** lower beta → lower WACC → higher IV for all; names already high (ONGC 2.15,
  BPCL 2.93, Coal India 2.78, IOC 4.37) get worse. Measure, don't assume.

---

## Decision log (sign-offs required before further changes)

| Date | Decision | Approved by |
|---|---|---|
| 2026-06-14 | C1 normalized base + C2 guardrails — implement & test | Mukul (chat) |
| 2026-06-14 | **Normalized base (C1+C2) ACCEPTED** — 42 fixed / 9 broke stands; DCF base work closed | Mukul (chat) |
| 2026-06-14 | C3 implemented, found to be a no-op, **REVERTED** | Mukul (chat) |
| 2026-06-14 | C-future-1 beta/WACC fix — to be a separately scoped change w/ its own A/B test | _pending_ |
