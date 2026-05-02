# Damodaran on Valuation — Practitioner Reference Guide
> Source: *Damodaran on Valuation* (2nd Ed.), Aswath Damodaran  
> Compiled for ERA equity analyst use. Covers models, formulas, assumptions, limitations, and company-type fit.

---

## TABLE OF CONTENTS
1. [The Three Approaches to Valuation](#1-the-three-approaches)
2. [DCF Models — Equity Side](#2-dcf-models--equity-side)
   - [Dividend Discount Model (DDM)](#21-dividend-discount-model-ddm)
   - [Free Cash Flow to Equity (FCFE)](#22-free-cash-flow-to-equity-fcfe)
3. [DCF Models — Firm Side](#3-dcf-models--firm-side)
   - [FCFF / Cost of Capital Model](#31-fcff--cost-of-capital-model)
   - [Adjusted Present Value (APV)](#32-adjusted-present-value-apv)
   - [Excess Return / EVA Model](#33-excess-return--eva-model)
4. [Relative Valuation — Equity Multiples](#4-relative-valuation--equity-multiples)
   - [P/E Ratio](#41-pe-ratio)
   - [PEG Ratio](#42-peg-ratio)
   - [P/BV (Price to Book Value)](#43-pbv-price-to-book-value)
   - [P/S (Price to Sales)](#44-ps-price-to-sales)
5. [Relative Valuation — Value (Enterprise) Multiples](#5-relative-valuation--value-enterprise-multiples)
   - [EV/EBITDA](#51-evebitda)
   - [EV/EBIT](#52-evebit)
   - [EV/Sales](#53-evsales)
   - [EV/Capital (Invested Capital)](#54-evcapital-invested-capital)
6. [Contingent Claim / Options-Based Valuation](#6-contingent-claim--options-based-valuation)
7. [Discount Rate Estimation](#7-discount-rate-estimation)
8. [Terminal Value — Key Principles](#8-terminal-value--key-principles)
9. [Loose Ends — Adjustments to Base Valuation](#9-loose-ends--adjustments-to-base-valuation)
10. [Model Selection by Company Type](#10-model-selection-by-company-type)
11. [Red Flags and Common Errors](#11-red-flags-and-common-errors)

---

## 1. THE THREE APPROACHES

| Approach | Core Idea | When Best Used |
|---|---|---|
| **Discounted Cash Flow (DCF)** | Value = PV of expected future cash flows | When you have a stable, forecastable business with meaningful cash flows |
| **Relative Valuation** | Value = How comparable firms are priced on standardised multiples | When comparable firms exist; quick sanity check; market-pricing context |
| **Contingent Claims (Options)** | Value = Option pricing applied to equity/assets with option-like payoffs | When firm has significant optionality: distress, patents, natural resources, early-stage |

> **Damodaran's key insight**: All three approaches, done correctly, should yield *similar* values. Wide divergences signal either a mispriced market, wrong comparable selection, or faulty assumptions — not that one model is "better."

> **Principle of Parsimony**: Always use the simplest model that adequately captures the firm's value drivers. Adding complexity without adding information degrades accuracy.

---

## 2. DCF MODELS — EQUITY SIDE

### 2.1 Dividend Discount Model (DDM)

#### What it is
Values equity as the present value of *expected future dividends*. The strictest definition of what an equity investor actually receives.

#### Formulas

**Gordon Growth (Stable Growth) — 1-stage:**
```
P₀ = DPS₁ / (Ke − gn)

where:
  DPS₁  = Expected dividend next period = DPS₀ × (1 + gn)
  Ke    = Cost of equity (Rf + β × ERP)
  gn    = Stable perpetual growth rate (≤ nominal GDP growth rate)
```

**2-Stage DDM:**
```
P₀ = Σ [DPSt / (1+Ke)^t]  for t=1 to n  +  [Pn / (1+Ke)^n]

where Pn = DPSn+1 / (Ke,stable − gn)
```

**Payout ratio consistency (terminal phase):**
```
Retention ratio = g / ROE
Payout ratio    = 1 − (g / ROE)
```

#### Key Assumptions
- Dividends are a good proxy for the cash flows the firm *can* return to equity holders
- Dividends grow at a sustainable rate related to earnings retention and ROE
- Ke > gn (otherwise model explodes)
- Firm is in perpetual operation (going concern)

#### Limitations & When NOT to Use
- **Non-dividend-paying firms**: Model assigns zero or near-zero value; completely breaks down for growth companies that retain all earnings
- **Firms paying abnormal dividends**: Firms paying more than FCFE will look overvalued; firms paying far less than FCFE will look undervalued — DDM becomes a floor on value
- **Buyback-heavy firms**: Dividends alone miss the full return; use FCFE instead
- **Cyclical firms**: Dividends lag earnings; single-year dividends are a bad input
- **Financial firms with complex capital structures**: Requires care; use P/B + Excess Return model as complement
- **DDM < FCFE always** when the firm retains cash that earns ≥ cost of equity — the models converge only when payout ratio = FCFE yield and excess cash earns exactly cost of equity

#### Best For
- **Mature, stable dividend-paying companies**: Consumer staples, utilities, large telecoms
- **Banks and financial institutions**: Where dividends are regulated and meaningful
- **High-dividend-yield stocks** where dividend history is long and predictable
- **REITs** (where near 100% payout is mandated)

---

### 2.2 Free Cash Flow to Equity (FCFE)

#### What it is
Values equity as the PV of cash flows *available* to equity holders after debt payments, reinvestment needs, and working capital changes — whether or not it's paid out as dividends.

#### Formula

**FCFE Calculation:**
```
FCFE = Net Income
     − (CapEx − Depreciation) × (1 − Debt Ratio)
     − ΔWorking Capital × (1 − Debt Ratio)

Equivalently:
FCFE = Net Income − Net CapEx − ΔNWC + Net New Debt Issued
```

**Stable Growth FCFE Model:**
```
Value of Equity = FCFE₁ / (Ke − gn)

where FCFE₁ = FCFE₀ × (1 + gn)
Equity Reinvestment Rate = g / ROE
FCFE = Net Income × (1 − Equity Reinvestment Rate)
```

**2-Stage FCFE Model:**
```
Value = Σ [FCFEt / (1+Ke)^t]  for t=1..n  +  [FCFEn+1 / (Ke,stable − gn)] / (1+Ke)^n
```

#### Key Assumptions
- Debt ratio is stable (or changes predictably)
- Net income is the correct measure of equity earnings (not distorted by non-cash items or one-offs)
- Reinvestment needs grow in proportion to earnings
- Ke > gn

#### Limitations & When NOT to Use
- **Financial firms** (banks, insurance): Debt is raw material, not financing — defining "net capital expenditure" and "working capital" is ambiguous; use FCFE with care or switch to DDM/P/B Excess Return
- **Negative or volatile FCFE**: High capex phases of growth companies make FCFE negative; DCF still works but requires longer explicit forecast horizon
- **When firm's debt ratio is changing rapidly**: The equity reinvestment rate calculation becomes unstable; APV may be preferable
- **When FCFE ≫ dividends consistently**: Management is likely hoarding cash; value depends on assumptions about eventual deployment

#### Best For
- **Non-dividend-paying growth companies**: Tech, e-commerce, pharma
- **Companies returning capital via buybacks** rather than dividends
- **Firms with stable, predictable leverage** and clear reinvestment patterns
- **Private company equity valuation** (no dividend history to use)
- **Takeover/M&A context**: FCFE > DDM for control situations since new owner can redirect cash flows

---

## 3. DCF MODELS — FIRM SIDE

### 3.1 FCFF / Cost of Capital Model

#### What it is
Values the *entire firm* (debt + equity) by discounting pre-debt, after-tax operating cash flows at WACC. Equity value = Firm Value − Debt.

#### Formula

**FCFF Calculation:**
```
FCFF = EBIT × (1 − Tax Rate)
     − Net CapEx
     − ΔWorking Capital

Or: FCFF = FCFE + Interest × (1 − Tax Rate) + Principal Repayments − New Debt
```

**Stable Growth FCFF Model:**
```
Value of Firm = FCFF₁ / (WACC − gn)

where FCFF₁ = FCFF₀ × (1 + gn)
Reinvestment Rate = gn / ROIC
FCFF = EBIT(1-t) × (1 − Reinvestment Rate)
```

**WACC:**
```
WACC = Ke × [E/(D+E)]  +  Kd × (1−t) × [D/(D+E)]

where:
  Ke  = Cost of equity (CAPM or multi-factor)
  Kd  = Pre-tax cost of debt
  t   = Marginal corporate tax rate
  D,E = Market values of debt and equity
```

**2-Stage FCFF:**
```
Value = Σ [FCFFt / (1+WACC)^t]  for t=1..n  
      + [FCFFn+1 / (WACC,stable − gn)] / (1+WACC)^n
```

#### Key Assumptions
- WACC is the correct blended cost of capital
- Debt ratio is reasonably stable or converges to target
- ROIC and reinvestment rate link growth consistently
- Terminal growth ≤ GDP nominal growth
- Terminal beta converges to 0.8–1.2 range

#### Limitations & When NOT to Use
- **Financial firms**: WACC breaks down — cannot cleanly separate operating from financing cash flows; deposits in banks are not "debt" in the corporate sense
- **When leverage is changing dramatically**: Use APV instead (handles changing debt tax shields better)
- **Highly distressed firms**: Negative FCFFs for extended periods make terminal value dominate; supplement with APV and distress probability weighting
- **Firms with massive off-balance-sheet liabilities**: Lease-adjusted or pension-adjusted WACC needed
- **Very capital-light businesses**: Net CapEx ≈ 0 can make FCFF look large; ensure reinvestment through working capital is captured

#### Best For
- **Manufacturing, industrial, and capital-intensive firms** with stable capital structures
- **Diversified conglomerates**: Sum-of-parts FCFF by segment
- **Leveraged buyout (LBO) targets**: Where debt paydown trajectory is explicit
- **Cross-border comparisons**: EV-based, unaffected by different leverage conventions

---

### 3.2 Adjusted Present Value (APV)

#### What it is
Separates the value of a firm's operating assets (as if unlevered) from the value of financing side effects (primarily tax shields on debt and expected bankruptcy costs).

#### Formula
```
APV = Unlevered Firm Value + PV(Tax Shield) − PV(Expected Bankruptcy Cost)

Unlevered Firm Value = FCFF / (ρu − gn)
  where ρu = Unlevered cost of equity = Rf + βu × ERP

PV(Tax Shield) = Tax Rate × Debt  [if debt is permanent]
               = Tax Rate × Kd × Debt / Kd  [perpetuity]

PV(Expected Bankruptcy Cost) = P(Distress) × Bankruptcy Cost
```

**Unlevering/Relevering Beta:**
```
βu = βL / [1 + (1−t) × D/E]     [Hamada formula]
βL = βu × [1 + (1−t) × D/E]
```

#### Key Assumptions
- Tax shields are valued at cost of debt (they have debt-like risk)
- Bankruptcy costs can be estimated as % of going-concern value
- Unlevered beta is constant across the analysis

#### Limitations
- **Complexity**: Requires separate estimation of tax shield, bankruptcy probability, and distress cost
- **Circular**: Optimal debt is being solved for using APV, but APV itself requires debt input
- **Bankruptcy cost estimation** is subjective — ranges from 10% to 40% of firm value in distress
- **Not suited to financial firms** for same reasons as FCFF/WACC

#### Best For
- **LBOs** where debt ratio changes significantly year-by-year
- **Project finance** where tax shields are contractually defined
- **Distressed firms** — APV cleanly separates going-concern value from distress cost
- **Firms with net operating losses (NOLs)** — tax shields delay; APV captures this explicitly
- **Cross-border M&A** where target has different tax structures

---

### 3.3 Excess Return / EVA Model

#### What it is
Value of firm = Capital Invested + PV of excess returns (ROIC − WACC) on existing and future investments.

#### Formula
```
Value of Firm = Capital Invested Today + PV(Excess Returns)

Annual Excess Return = (ROIC − WACC) × Capital Invested

If excess returns persist g years then decline:
Value of Firm = Capital + Σ[(ROIC−WACC)×Capital/(1+WACC)^t]

Equity version (P/B Excess Return):
Value of Equity = Book Equity + PV[(ROE − Ke) × Book Equity]
P/B = 1 + PV(Excess Returns) / Book Equity
```

#### Key Assumptions
- Accounting book value reasonably approximates economic capital invested
- Excess returns are sustainable for the forecast horizon, then fade to zero
- ROIC and WACC are stable or change predictably

#### Limitations
- **Accounting distortions**: R&D expensing, goodwill write-offs, and lease treatment can severely distort book capital and hence "excess returns" — requires capitalisation adjustments
- **Cyclical industries**: ROIC swings wildly; one-year EVA is a poor proxy for intrinsic value
- **Not directly applicable to financial firms** without redefining capital (equity capital only, not total capital) — use P/B Excess Return variant for banks
- **Intangible-heavy firms**: Capitalised intangibles must be included in invested capital; if ignored, ROIC looks inflated

#### Best For
- **Stable, asset-heavy industrials** where book capital approximates replacement cost
- **Banks and NBFCs**: P/B Excess Return model is the gold standard — directly links P/B ratio to ROE spread over Ke
- **Performance attribution**: Excellent for understanding where value is created/destroyed
- **Capital allocation decisions** within diversified companies

---

## 4. RELATIVE VALUATION — EQUITY MULTIPLES

> **Core principle**: Multiples are not assumptions-free. Every multiple implicitly assumes growth, risk, and cash flow profiles are identical to the comparable firm set. If they are not, adjustments are mandatory.

### 4.1 P/E Ratio

#### Formula & Fundamentals
```
P/E = Payout Ratio × (1 + gn) / (Ke − gn)   [stable growth, Gordon growth derivation]

Companion variable: Expected EPS growth rate
Key drivers: Growth > Risk (Ke) > Payout Ratio
```

**Market regression (US, Jan 2006):**
```
P/E = 6.75 + 113.1(EPS growth) − 0.919(Beta) + 7.33(Payout ratio)   R² = 30.6%
```

#### Limitations
- **Negative earnings**: Cannot be computed; meaningless
- **Cyclical firms**: Use normalised (mid-cycle) earnings, not trailing 1-year EPS
- **One-off items**: Goodwill write-offs, restructuring charges — always use recurring EPS
- **Different accounting standards**: EPS not comparable across geographies without adjustments
- **High-leverage firms**: EPS is amplified by debt — two identical operating businesses can have wildly different P/Es; prefer EV/EBIT for comparisons
- **Acquisitive firms**: Purchase accounting distorts EPS; goodwill amortisation or impairment makes P/E noisy

#### Best For
- **Stable, low-leverage, mature companies** with predictable earnings: Consumer staples, utilities
- **Broad market valuation**: Index-level P/E vs. historical averages
- **Sector comparisons** where leverage and accounting are similar across peers

---

### 4.2 PEG Ratio

#### Formula
```
PEG = P/E / Expected EPS Growth Rate (%)

Rule of thumb: PEG < 1 = potentially undervalued; PEG > 1.5 = potentially overvalued
(Assuming similar risk profiles)

Better regression (accounts for non-linearity):
PEG = 4.27 − 0.83×ln(Growth) − 0.417(Beta) + 0.769(Payout)   R² = 21.5%
```

#### Limitations
- **Assumes linear P/E-to-growth relationship** — empirically false; high-growth firms cluster with low PEG because the relationship is concave
- **Ignores risk entirely**: A high-beta firm and a low-beta firm with the same growth will have the same PEG but the high-beta firm is riskier
- **Growth horizon matters**: 1-year vs. 5-year growth assumptions produce very different PEGs
- **Negative earnings base**: Undefined when EPS is negative

#### Best For
- **Rough-cut screen** across high-growth sectors (tech, pharma, consumer discretionary)
- **Comparing firms with similar risk** within a narrow peer group
- **NOT for cross-sector comparisons** without risk adjustment

---

### 4.3 P/BV (Price to Book Value)

#### Formula & Fundamentals
```
P/BV = ROE × Payout Ratio × (1 + gn) / (Ke − gn)   [stable growth]

Simplified: P/BV = (ROE − gn) / (Ke − gn)

Companion variable: Return on Equity (ROE)

Market regression (US banks, Jan 2006):
P/BV = 0.434 + 14.12(ROE)   R² = 65%

Broad market regression:
P/BV = −0.49 + 17.60(ROE) + 0.16(Payout) − 0.534(Beta) + 11.90(Growth)   R² = 55.6%
```

#### Interpretation
- P/BV > 1 is justified only if ROE > Ke
- P/BV = 1 means ROE = Ke (no value creation, no destruction)
- P/BV < 1 means the market expects ROE < Ke (value destruction)

#### Limitations
- **Asset-light firms**: Book equity may be minimal for software/service companies; P/BV becomes meaningless (extreme values)
- **Accounting distortions**: Goodwill, write-downs, and R&D expensing affect book value inconsistently
- **Negative book equity**: Undefined; highly leveraged or loss-making firms can have negative equity
- **Industry differences**: Cannot compare book value of a bank (mostly financial assets) to a manufacturer

#### Best For
- **Banks and financial institutions**: Gold standard — book value of loans/assets is meaningful
- **Capital-intensive industrials**: Steel, cement, power — book value approximates replacement cost
- **Value screening**: Low P/BV + improving ROE = classic value investment signal

---

### 4.4 P/S (Price to Sales)

#### Formula & Fundamentals
```
P/S = Net Margin × Payout Ratio × (1 + gn) / (Ke − gn)

Companion variable: Net Profit Margin

Sector regression (specialty retail):
P/S = −0.107 + 25.45(Net Margin)   R² = 68%
```

#### Limitations
- **Revenue without profitability is meaningless**: A firm burning cash can have a high P/S and still be overvalued; always pair P/S with margin trajectory
- **Revenue recognition differences**: Gross vs. net reporting; upfront vs. deferred — not comparable across firms without adjustment
- **High-margin vs. low-margin peers**: A 5% margin retailer and a 25% margin retailer cannot be compared on P/S without adjusting for margins

#### Best For
- **Early-stage / unprofitable companies** where earnings and EBITDA are negative
- **Distressed firms** where revenue is the last remaining positive financial metric
- **Retail and consumer businesses** where revenue is consistent and margin comparisons are meaningful
- **SaaS/subscription businesses**: ARR multiples are a variant of P/S

---

## 5. RELATIVE VALUATION — VALUE (ENTERPRISE) MULTIPLES

> Enterprise multiples are preferred over equity multiples when comparing across firms with different leverage. EV = Market Cap + Debt − Cash.

### 5.1 EV/EBITDA

#### Formula & Fundamentals
```
EV/EBITDA = (1 − Tax Rate) / (WACC − gn)   [stable, simplified]

More precisely derived from FCFF: 
EV/EBITDA depends on WACC, growth, tax rate, CapEx-to-EBITDA ratio, WC/EBITDA ratio

Market regression:
EV/EBITDA = 0.03 − 5.14(Tax Rate) + 1.20(ROC) − 1.68(Reinvestment Rate) + 129.6(g)
R² = 50.9%
```

#### Limitations
- **Ignores CapEx**: Two firms with identical EBITDA but very different maintenance CapEx are not comparable — prefer EV/EBIT or EV/FCFF for capital-intensive businesses
- **Ignores tax differences**: Two firms in different tax regimes are not comparable on EV/EBITDA
- **Distorted by large D&A**: Asset-heavy firms (telecoms, utilities) with heavy depreciation look cheap on EV/EBITDA but may not be
- **Acquisition accounting**: Post-merger depreciation charges make EV/EBITDA look better for acquirers
- **Financial firms**: EBITDA is not applicable — interest is not a financing cost but operating cost for banks

#### Best For
- **Capital-intensive industries**: Manufacturing, telecoms, real estate, oil & gas
- **LBO valuation**: Standard entry/exit multiple in private equity
- **Cross-border comparisons**: Less distorted by tax rate differences than P/E
- **Quick sanity check** on DCF-derived valuations

---

### 5.2 EV/EBIT

#### Formula
```
EV/EBIT = (1 − Tax Rate) / (WACC − gn)   [adjusted for reinvestment]

Market regression:
EV/EBIT = 4.30 − 13.8(Tax Rate) − 2.32(Reinvestment Rate) + 143.7(g)   R² = 40.6%
```

#### Limitations
- **Negative EBIT**: Cannot be computed for loss-making firms
- **Depreciation policy differences**: EBIT is after depreciation; accelerated vs. straight-line creates incomparability
- **One-off charges**: Restructuring, write-offs in EBIT distort comparisons — use normalised EBIT

#### Best For
- **Cross-sector comparisons** where CapEx differences matter (better than EV/EBITDA)
- **Service companies** with minimal D&A (where EBIT ≈ EBITDA anyway)

---

### 5.3 EV/Sales

#### Formula & Fundamentals
```
EV/Sales = After-Tax Operating Margin × (1 − Reinvestment Rate) / (WACC − gn)

Companion variable: After-tax operating margin

Market regression:
EV/Sales = −1.24 + 8.55(Op Margin) + 24.1(g) + 0.76(RIR)   R² = 52.6%

Sector regression (specialty chemicals):
EV/Sales = 1.10 + 5.71(After-tax Op Margin)   R² = 29.3%
```

#### Limitations
- **Revenue without margin is uninformative**: Never compare EV/Sales without controlling for margins — a 2% margin firm should trade at a far lower EV/Sales than a 20% margin firm
- **Revenue recognition**: Gross vs. net reporting makes EV/Sales non-comparable
- **Cyclical revenues**: Using trough revenues in a down cycle will overstate value

#### Best For
- **Early-stage and pre-profitable firms**: Revenue is positive even when earnings are not
- **Rapidly growing companies**: Where future revenues (5-year forward) are used and discounted back
- **Retail and distribution businesses**
- **Distressed firms** where EBITDA is negative but revenue is meaningful

---

### 5.4 EV/Capital (Invested Capital)

#### Formula & Fundamentals
```
EV/Capital = (ROIC − gn) / (WACC − gn)   [stable growth, mirrors P/BV relationship]

Companion variable: Return on Capital (ROIC)

Market regression:
EV/Capital = −1.35 + 12.6(ROC) + 27.0(g) − 0.7(RIR) − 0.10(Debt/Capital)   R² = 57.3%
```

#### Limitations
- **Accounting distortions in invested capital**: R&D capitalisation, goodwill, and off-balance-sheet items
- **Negative invested capital**: Possible in capital-light businesses with large payables

#### Best For
- **Firms with shifting leverage**: EV/Capital is more stable than P/BV when D/E changes frequently
- **Industrial and manufacturing** firms where capital base is meaningful
- **When comparing across firms with different leverage within same sector**

---

## 6. CONTINGENT CLAIM / OPTIONS-BASED VALUATION

### When Equity is an Option
When a firm is distressed (equity value < debt face value), equity becomes a *call option* on firm assets:

```
Equity Value = Call Option on Firm Assets
  S  = Value of firm's assets (estimated from DCF or market)
  K  = Face value of debt outstanding
  t  = Duration of debt (years to maturity)
  σ  = Volatility of firm asset value
  r  = Risk-free rate
```
Use Black-Scholes or binomial model. This approach is especially relevant when:
- Going-concern DCF gives negative equity value, but equity is clearly not worthless
- The firm has a real chance of either surviving (equity valuable) or failing (debt holders take assets)

### Natural Resource / Patent Firms
```
Patent/Resource Value = Option value where:
  S  = PV of cash flows from developing resource/patent
  K  = Cost of development
  t  = Life of patent / time before resource exhausts
  σ  = Volatility of resource/product price
```

#### Limitations
- **Asset value estimation**: Hard to observe firm asset value directly; must be backed out from equity price iteratively
- **Option pricing assumptions**: Log-normal distribution, constant volatility — neither holds perfectly
- **Intermediate cash flows**: Debt coupons and dividends complicate the clean option structure
- **Management has options too**: Employee stock options are claims on firm value and dilute equity

#### Best For
- **Deeply distressed firms** where traditional DCF gives nonsensical results
- **Natural resource companies**: Oil, mining — license/reserve valuation
- **Pharma/Biotech**: Pipeline of patents with uncertain development outcomes
- **Startups**: VC valuation via real options on uncertain future businesses

---

## 7. DISCOUNT RATE ESTIMATION

### Cost of Equity — CAPM
```
Ke = Rf + β × ERP

where:
  Rf  = Risk-free rate (long-term government bond yield, same currency as cash flows)
  β   = Equity beta (levered; from regression or bottom-up)
  ERP = Equity Risk Premium (market premium; for India ≈ 5–6%)
```

### Beta Estimation — Bottom-Up (Damodaran's Preferred Method)
```
Step 1: Identify industry(ies) the firm operates in
Step 2: Find average unlevered beta of comparable firms in each industry:
        βu = βL / [1 + (1−t) × D/E]   (unlever each comparable's regression beta)
Step 3: Relever with THIS company's D/E and tax rate:
        βL = βu × [1 + (1−t) × D/E]

Advantage: Reduces noise from historical regression (standard error of ~0.20 per stock)
```

**Why regression beta is noisy:**
- Based on 2–5 year historical data; firm may have changed
- Standard error ≈ 0.20 means 67% confidence interval is ±0.20 around point estimate
- Daily returns create nontrading bias (underestimates beta for illiquid stocks)
- Index choice matters (local vs. global)

### Rule of Thumb — Stable Growth Beta
> Beta in terminal phase should not exceed **1.2**. Two-thirds of all firms fall between 0.8 and 1.2. If you assume perpetual growth in a volatile sector, you are implicitly assuming the firm pivots toward average-market risk. Commodity firms with naturally low betas can retain them if growth ≤ inflation.

### Stable Growth Rate Constraint
```
gn ≤ Nominal GDP growth rate of economy where firm operates
gn ≤ Risk-free rate (simple rule of thumb)

For India (as of 2025):
  Risk-free rate ≈ 7%
  Nominal GDP growth ≈ 10–11% (real 6–7% + inflation 4%)
  Therefore terminal growth for Indian firms: 5–7% max
```

### WACC Inputs
```
WACC = Ke × E/(D+E) + Kd × (1−t) × D/(D+E)

Use MARKET VALUE weights (not book values)
Kd = yield to maturity on existing debt OR cost of new debt at current rating
Tax rate = MARGINAL tax rate (not effective tax rate, which may be depressed by carry-forwards)
```

---

## 8. TERMINAL VALUE — KEY PRINCIPLES

Terminal value often represents 60–80% of a DCF valuation. Getting it wrong overwhelms everything else.

### Stable Growth Model (Preferred)
```
Terminal Value (Firm) = FCFFn+1 / (WACC − gn)
Terminal Value (Equity) = FCFEn+1 / (Ke − gn)

Reinvestment rate at terminal phase = gn / ROIC_stable
FCFF_terminal = EBIT(1−t) × (1 − Reinvestment Rate)

If ROIC_stable = WACC → terminal value does not change with growth rate
  (excess returns determine value, not growth per se)
```

### Critical Consistency Rules
1. **Stable beta ≤ 1.2** — if you grow forever at 6%, assume the firm is average risk by then
2. **Reinvestment must match growth** — if you assume 5% growth but 0% reinvestment, you're assuming ROIC = ∞; inconsistent
3. **Debt ratio in stable phase** — mature firms carry more debt; update WACC for terminal phase
4. **Return on capital should move toward cost of capital** — excess returns are hard to sustain in perpetuity; set ROC = WACC as conservative assumption or use industry average
5. **Currency consistency** — if cash flows are in INR, growth rate must be nominal INR rate; don't mix real growth with nominal discount rates

### Multiple Approach (Avoid for Intrinsic Valuation)
Using terminal EV/EBITDA or P/E multiple from comparables converts DCF into a hybrid relative valuation — the terminal value then reflects market pricing, not intrinsic fundamentals. Use only as a sanity check.

---

## 9. LOOSE ENDS — ADJUSTMENTS TO BASE VALUATION

### 9.1 Cash and Cross Holdings
```
Firm Value (Operating) + Cash & Marketable Securities = Total Firm Value
Equity Value = Total Firm Value − Debt

Cash should be taken at face value UNLESS:
  - Management has a history of value-destroying acquisitions → discount by agency cost
  - Trapped cash (foreign subsidiaries with high repatriation tax) → discount for tax leakage
  - Excess cash earning below risk-free rate consistently → a slight discount is justified

Cross holdings:
  - Minority (<20%): Use market value if listed; book value understates
  - Significant (20–50%): Proportional share of value
  - Majority (>50%): Already consolidated; minority interest must be subtracted
```

### 9.2 Employee Stock Options (ESOs)
```
Value of ESOs = Black-Scholes value × Number of options outstanding

Equity Value (Common) = DCF Equity Value − ESO Value
Value per share       = Equity Value / Shares outstanding (actual; not diluted)

Do NOT use diluted share count AND subtract option value — this double-counts dilution.
```

### 9.3 Intangibles
- **Standalone intangibles (brand, patents generating cash flows)**: DCF value directly
- **Embedded intangibles (R&D, customer relationships)**: Capitalise historical R&D → add to invested capital → compute ROIC
- **Option-like intangibles (undeveloped patents, licenses)**: Use option pricing

### 9.4 Control Premium
```
Value of Control = Optimal Firm Value − Status Quo Firm Value

Control premium is worthless if:
  - Firm is already optimally managed
  - Acquirer cannot change management behaviour

Control premium is large when:
  - Firm is poorly managed (low margins vs. sector, poor capital allocation)
  - Acquirer has clear operational improvement plan

Typical range: 20–40% of pre-bid market price, but justified amount varies entirely by
improvement potential — do not apply a standard % without analysis.
```

### 9.5 Illiquidity Discount
For private companies or thinly traded public stocks:

| Method | Typical Discount | Notes |
|---|---|---|
| Fixed restricted stock discount | 25–35% | Blunt instrument; overstates for large, healthy firms |
| Adjusted (Silber model) | 10–20% | Adjusts for revenues and financial health |
| Synthetic bid-ask spread | 10–15% | Better grounded; uses firm characteristics |
| Option-based (Damodaran) | 8–15% | Most theoretically sound; uses volatility & holding period |

For discount rate adjustment: add 2–4% illiquidity premium to cost of equity for private firms.

**Private company vs. public company multiples:** Private firms transact at ~20–30% discount to public comparables on EV/EBIT and EV/EBITDA (Koeplin et al.). Adjust comparable-based valuations accordingly.

### 9.6 Distress Adjustments
```
For distressed firms, DCF going-concern value must be probability-weighted:

Expected Firm Value = Going Concern DCF × (1 − P_distress) 
                    + Distress Sale Proceeds × P_distress

Distress sale proceeds ≈ 15–50% of book asset value (depends on asset tangibility)
P_distress: estimate from bond spreads, Altman Z-score, or CDS spreads

For relative valuation of distressed firms:
  - Use EV/Sales or EV/EBITDA (not P/E or P/BV)
  - Compare to other distressed firms, OR
  - Apply rating-class multiple discount to healthy comparables
```

### 9.7 Synergy Value (M&A)
```
Synergy Value = DCF(Combined) − DCF(A standalone) − DCF(B standalone)

Types:
  Operating synergies: Revenue enhancement, cost savings, better pricing power
  Financial synergies: Debt capacity increase, tax loss utilisation

Rules:
  - Synergies take time to materialise → discount them
  - Acquirer should pay ≤ synergy value as premium (not more)
  - Most acquirers overpay; synergy should be verified against operational specifics
```

---

## 10. MODEL SELECTION BY COMPANY TYPE

### Quick Reference Matrix

| Company Type | Primary Models | Secondary / Sanity Check | Avoid |
|---|---|---|---|
| **Mature dividend-paying (FMCG, Utilities, Consumer Staples)** | DDM (Gordon Growth), P/E, EV/EBITDA | FCFE, P/BV | APV (unnecessarily complex) |
| **Non-dividend growth company (Tech, E-commerce, Pharma)** | FCFE, FCFF/WACC | EV/Sales, EV/EBITDA | DDM (assigns near-zero value) |
| **Banks & Deposit-Taking Institutions** | P/BV + Excess Return (ROE vs Ke), DDM | FCFE adapted (dividends only) | FCFF/WACC (debt = raw material, not leverage); EV/EBITDA |
| **NBFCs / Financial Services (non-deposit)** | P/BV + Excess Return, FCFE | DDM | FCFF/WACC |
| **Insurance Companies** | DDM, P/BV | Embedded value models | FCFF/WACC |
| **Capital-intensive industrials (Steel, Cement, Infra)** | FCFF/WACC, EV/EBITDA | P/BV, EV/Capital | DDM (low dividends, cyclical) |
| **Natural Resource / Commodity** | FCFF/WACC (normalised prices), Option pricing (reserves) | EV/EBITDA, EV/Sales | P/E (too cyclical) |
| **Real Estate / REITs** | DDM (dividends mandated), NAV | P/BV, EV/EBITDA | FCFE (non-standard for property) |
| **Startups / Pre-revenue** | Venture Capital method, Option pricing | EV/Sales (forward), Scenario DCF | P/E, EV/EBITDA, DDM |
| **Distressed firms** | APV (separates distress cost), Option pricing (equity as call) | EV/Sales, EV/Book (distressed comps) | Standard DCF (going concern assumption fails) |
| **Holding companies / Conglomerates** | SOTP (sum-of-parts DCF per segment) | EV/EBITDA per segment | Single consolidated P/E |
| **Cyclical firms (Autos, Chemicals)** | FCFF with normalised margins, EV/EBITDA | P/BV | Trailing P/E (misleading at earnings peaks/troughs) |
| **High-growth SaaS / Subscription** | FCFE, EV/Sales (forward ARR multiple) | EV/Gross Profit | P/E (negative earnings); EV/EBITDA (negative EBITDA) |
| **Private companies** | DCF (FCFF or FCFE) with illiquidity discount | Revenue/EBITDA multiple from private comps with discount | Direct application of public multiples without illiquidity adjustment |

---

### Detailed Notes by Company Type

#### Banks and Deposit-Taking Institutions
- **Never use FCFF/WACC**: Cannot define capital expenditure, working capital, or "debt" in the traditional sense. Deposits are the raw material of banking, not financial leverage. Applying D/E-based relevering to bank deposits produces nonsensical betas.
- **P/BV + ROE excess return** is the preferred framework. A bank trading at P/BV > 1 is justified only if ROE > Ke. A bank with ROE = 12% and Ke = 10% should trade at P/BV ≈ 1.5–2x.
- **DDM works** when dividends are regulated, consistent, and reflect sustainable payout. Large PSU banks often pay structured dividends.
- **Ke for banks**: Use Damodaran's sector levered beta directly (deposits are not financial leverage; relevering is inappropriate). Indian money-center bank β ≈ 0.55–0.65.

#### NBFCs (Non-Banking Financial Companies)
- Use FCFE or P/BV + Excess Return
- **Damodaran beta relevering DOES apply** — NBFC market borrowings (NCDs, commercial paper, bank credit lines) ARE financial leverage in the corporate finance sense
- Relever using: βL = βu × [1 + (1−t) × D/E] where D = market borrowings, E = net worth
- For high-growth NBFCs (BAJFINANCE, Shriram Finance), Ke after relevering can reach 14–16%

#### Capital-Intensive Cyclicals (Steel, Cement, Power)
- Always normalise earnings over a full cycle before applying multiples
- EBITDA margin at trough, mid-cycle, and peak can vary 200–500 bps — use mid-cycle
- EV/EBITDA preferred over P/E (avoids amplified cyclicality from leverage)
- FCF can be negative during capex cycles — use multi-stage DCF; don't penalise for normal expansion capex

#### High-Growth Tech / SaaS
- P/E is meaningless; EV/EBITDA often negative
- Use EV/Revenue (forward ARR, NTM revenue)
- Pair with gross margin to adjust EV/Sales: higher margin businesses deserve much higher multiples
- DCF requires long explicit forecast (10–15 years) before reaching stable growth
- Terminal growth assumption is critical — err toward conservative (5–6%) even for Indian software firms

#### Distressed / Near-Bankruptcy Firms
- Standard DCF assumes going concern — overvalues severely distressed firms
- Use probability-weighted approach: expected value = (1−P_default) × going_concern_DCF + P_default × distress_proceeds
- APV cleanly separates tax shield loss and bankruptcy cost
- For relative valuation: Use EV/Sales or EV/Book at their rating class, not sector average
- Equity as call option becomes useful when equity has near-zero DCF value but real optionality

---

## 11. RED FLAGS AND COMMON ERRORS

### In DCF

| Error | Why it's dangerous | Correction |
|---|---|---|
| Terminal growth > GDP | Model implicitly assumes the firm becomes larger than the economy | Cap gn at risk-free rate or nominal GDP growth |
| Terminal beta > 1.5 | Assumes perpetual high risk; terminal value becomes small/negative | Set stable beta ≤ 1.2 |
| CapEx = Depreciation in terminal phase for growth firms | Implies no reinvestment needed to sustain growth; violates consistency | Use Reinvestment Rate = gn / ROIC |
| Using effective tax rate throughout | Underestimates tax shield; effective rate is depressed by deductions | Use marginal tax rate |
| Mixing real cash flows with nominal discount rate (or vice versa) | Systematically under- or over-values | Consistently nominal or consistently real |
| Applying growth without excess return | If ROIC = WACC, growth adds zero value | Check: growth only creates value when ROIC > WACC |
| Discounting cash flows at cost of equity when using FCFF | Double-counts debt tax shield | Use WACC for FCFF; use Ke for FCFE/DDM |

### In Relative Valuation

| Error | Why it's dangerous | Correction |
|---|---|---|
| Comparing P/E across sectors with different leverage | Leverage amplifies P/E; capital-light firms will look expensive | Use EV/EBIT or EV/EBITDA for cross-leverage comparisons |
| Using trailing P/E for cyclicals at earnings peak | Peak earnings inflate denominator; stock looks cheap when it's expensive | Use normalised/mid-cycle earnings or EV/Sales |
| Applying PEG without risk adjustment | High-beta + high-growth firm looks cheap on PEG vs. low-beta peer | Regress PEG against growth AND beta |
| Using one comparable firm | Cherry-picking biases the result | Use median of sector group; exclude outliers |
| Ignoring negative-earnings firms when computing peer average | Survivorship bias; the universe looks more profitable than it is | Use harmonic mean or earnings yield approach |
| Applying public market multiples directly to private firms | Ignores 20–30% illiquidity discount | Apply 15–25% discount to EV/EBITDA or EV/Sales from public comps |
| Mixing TTM and NTM multiples in the same peer table | Inconsistency; growth firms look cheap on NTM, mature on TTM | Standardise all multiples to same period |

### In Discount Rate
- **Using historical return as cost of equity**: Historical equity returns include luck/market pricing shifts; forward-looking CAPM is more appropriate
- **Book value D/E for WACC**: Always use market value weights; book D/E can diverge wildly from market reality
- **Ignoring country risk**: For emerging market firms, add country risk premium to ERP; CRP = (country default spread) × (equity/bond volatility ratio) typically adds 2–5% for India

---

## QUICK-REFERENCE: KEY FORMULAS CHEATSHEET

```
── DCF ──────────────────────────────────────────────────────────────────
Value (Firm)  = FCFF₁ / (WACC − gn)                 [stable growth]
Value (Equity)= FCFE₁ / (Ke − gn)                   [stable growth]
DDM           = DPS₁ / (Ke − gn)                     [Gordon Growth]

FCFF = EBIT(1−t) − Net CapEx − ΔNWC
FCFE = Net Income − Net CapEx×(1−δ) − ΔNWC×(1−δ)   [δ = debt ratio]
                                                      + Net New Debt

Reinvestment Rate (firm)   = g / ROIC
Equity Reinvestment Rate   = g / ROE
Payout Ratio               = 1 − (g / ROE)

Terminal Value = Cash Flowₙ₊₁ / (Discount Rate − gn)

── DISCOUNT RATES ───────────────────────────────────────────────────────
Ke   = Rf + β × ERP                                  [CAPM]
WACC = Ke×[E/(D+E)] + Kd×(1−t)×[D/(D+E)]

βL   = βu × [1 + (1−t) × D/E]                       [relevering]
βu   = βL / [1 + (1−t) × D/E]                       [unlevering]

── MULTIPLES ────────────────────────────────────────────────────────────
P/E  = Payout × (1+g) / (Ke−g)
P/BV = ROE × Payout × (1+g) / (Ke−g)  = (ROE−g)/(Ke−g)
P/S  = Net Margin × Payout × (1+g) / (Ke−g)
EV/EBITDA ≈ (1−t) / (WACC−g)                         [approximate]
EV/Sales = Op Margin × (1−RIR) / (WACC−g)

── ADJUSTMENTS ──────────────────────────────────────────────────────────
APV  = Unlevered Value + PV(Tax Shield) − PV(Bankruptcy Cost)
Distress-Adj Value = Going Concern × (1−Pd) + Distress Proceeds × Pd
Control Value = Optimal DCF − Status Quo DCF
```

---

*Last updated: May 2026. Based on Damodaran on Valuation (2nd Ed., 2006). Damodaran's datasets (betas, ERP, country risk) updated annually at pages.stern.nyu.edu/~adamodar.*
