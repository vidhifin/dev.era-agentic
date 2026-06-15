# DCF Valuation — Methodology Reference

Canonical reference for how the engine values a company by Discounted Cash Flow, and how
beta is derived. Companion to `DCF_CHANGE_AUDIT.md` (which tracks *changes*); this file
describes the method *as it currently stands*.

Engine: `equity_analyst/equity_analyst.py` → `class DCFModel`. Live caller:
`era-server/valuation_route.py`. Last updated: 2026-06-14.

---

## Standing assumptions (constants, `equity_analyst.py` L165–170)

| Input | Value | Note |
|---|---|---|
| Risk-free rate | 7.0% | India 10-yr G-Sec |
| Equity risk premium (ERP) | 5.5% | India, 2026-calibrated |
| Terminal growth | 6.0% | long-run nominal growth, below the RFR ceiling |
| Corporate tax | 25% | effective |

---

## DCF flow (per company)

```
1. BASE FREE CASH FLOW  (the number we grow)
   ├─ explicit override (chat "what-if")? → use it
   ├─ NORMALIZED FCFF = EBIT(1−tax) + D&A − Capex − ΔWC
   │   ├─ operating margin used:
   │   │     cyclical & flat/falling margins → mid-cycle (median) margin
   │   │     cyclical & rising margins       → recent 3-yr avg   (turnaround guard)
   │   │     not cyclical                    → recent 3-yr avg
   │   │     (cyclical = own-history test: margin volatility / a loss year / deep trough)
   │   ├─ capex: median of years (smooths spikes), capped at 2× D&A for heavy reinvestors
   │   ├─ ΔWC: working-capital-days × revenue change (0 if unavailable)
   │   └─ if base ≤ 0 → abandon, fall back ↓
   └─ FALLBACK (legacy FCF), if normalized unavailable / non-positive:
         pure cyclical → 5-yr median · latest≤1.5×median → latest · spike → mean
         · latest negative → median of positive years · no history → avg net profit × 65%

2. DISCOUNT RATE (WACC)
   ├─ Cost of equity  Ke = 7% + β × 5.5%        (β: see Beta section)
   ├─ Cost of debt    Kd = (interest/debt, capped 20%) × (1−tax)
   └─ WACC = Ke·(E/V) + Kd·(D/V)                 (floored at 8%)

3. GROWTH SCHEDULE (10 years)
   ├─ rate: management guidance if available → else historical revenue CAGR × 0.8
   │        clamped 3–20%  (cyclicals floored at the terminal rate, not 3%)
   └─ years 1–5 hold the high rate; years 6–10 fade linearly toward terminal growth

4. PROJECT: base × (1+g) for each of the 10 years

5. TERMINAL VALUE (Damodaran reinvestment-consistent)
   ├─ terminal g = 6%
   ├─ reinvestment rate = g / ROIC
   └─ TV = FCF₁₀ × (1+g) × (1 − g/ROIC) / (WACC − g)
         (if ROIC ≤ g → value-destruction → plain Gordon growth)

6. DISCOUNT TO TODAY: Σ PV(years 1–10) + PV(terminal value) = Enterprise Value

7. BRIDGE TO PER-SHARE:
   ├─ Equity Value = Enterprise Value − net debt (debt − cash)
   └─ Intrinsic Value / share = Equity Value ÷ shares outstanding

8. VERDICT: Intrinsic Value vs market price → under / fairly / over-valued
   (DCF is ONE model; the final call blends it with P/E, EV/EBITDA, etc.)
```

---

## Beta — how β in step 2 is derived

The valuation app **reads** beta from a precomputed table (`company_betas`); it does not
compute beta at valuation time. A separate server-side job runs the regressions and writes
the table.

```
β
├─ PRIMARY: company_betas.blended_beta   (precomputed; refreshed by a server job)
│   │   blended_beta = 0.5 × Blume_beta + 0.5 × Damodaran_beta
│   │
│   ├─ Blume_beta = 0.67 × regression_beta + 0.33 × 1.0
│   │     regression_beta = OLS slope of daily stock returns vs Nifty-50
│   │       (table also stores r_squared and n_obs as reliability indicators)
│   │     the 0.67/0.33 shrinks the raw regression toward the market beta of 1.0
│   │
│   └─ Damodaran_beta = sector UNLEVERED β (Damodaran emerging-markets table),
│         relevered by the company's own D/E:
│         β_levered = β_unlevered × [1 + (1−tax) × D/E]
│
└─ FALLBACK: ext.infer_beta()  (only when the ticker is NOT in company_betas)
    ├─ deposit banks / insurance → Damodaran sector LEVERED β used as-is (no relevering)
    ├─ all others → sector unlevered β relevered by the company's D/E
    │     ⚠ this is the path that produced IndiGo's β = 9.7 (D/E 11.8) — the C4 cap target
    ├─ else → MoneyControl live β
    └─ else → hardcoded sector default → else 1.0
```

> **Verification status of the Blume/blend weights: VERIFIED (2026-06-14).** The builder
> script is not on the server (the `company_betas` table was populated by a one-off/external
> job and copied over), so the weights were verified **empirically against the table itself**
> across all 2,443 rows:
> - `blume_beta = 0.67 × regression_beta + 0.33` → max residual **0.0001** (exact).
> - `blended_beta = 0.50 × blume_beta + 0.50 × damodaran_beta` → mean residual **0.004**,
>   back-solved blend weight median **0.500** (exact). One outlier row (resid 7.5) out of
>   2,443 — immaterial.
>
> Caveat: because no builder script exists on the box, the table is **static** — betas only
> refresh if that external job is re-run. There is no cron regenerating it.

---

## Where the model is weakest (known, by design)

- A conservative FCFF DCF reads premium, richly-valued quality compounders as expensive
  (IV < price). That is expected; the blend with P/E and EV/EBITDA absorbs it.
- Deep cyclicals (low ROIC) get small terminal values — theoretically correct, but DCF is a
  poor sole lens for them; relative/asset-based methods matter more.
- See `DCF_CHANGE_AUDIT.md` for the top-250 test results and open levers (ERP / terminal).
