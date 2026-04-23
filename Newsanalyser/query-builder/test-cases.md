# Query Builder — Test Cases

10 complex queries covering all parsing patterns, metric combinations, and edge cases.

---

## TC-01 · Classic Consistent Compounder

**Query:**
```
ROCE above 20% and revenue CAGR above 15% for 5 years and consistent profit and debt to equity below 0.5
```

**Expected parsed filters:**
| Metric | Op | Value |
|---|---|---|
| roce | gt | 0.20 |
| rev_cagr_5y | gt | 0.15 |
| profit_consistent_5y | eq | true |
| de_ratio | lt | 0.50 |

**Expected sort:** market_cap_cr DESC  
**Expected results:** ~15–25 stocks (TCS, Infosys, Asian Paints, Pidilite, Marico likely)  
**Confidence level:** high

---

## TC-02 · Graham Value Screen

**Query:**
```
price below Graham Number and debt to equity below 1 and market cap above 500 crore
```

**Expected parsed filters:**
| Metric | Op | Value |
|---|---|---|
| cmp_vs_graham | lt | 1.0 |
| de_ratio | lt | 1.0 |
| market_cap_cr | gt | 500 |

**Expected behaviour:** `cmp_vs_graham` resolves to `(cmp / NULLIF(graham_number, 0)) < 1.0`  
**Expected results:** ~5–20 stocks (typically mid/small-cap value plays)  
**Confidence level:** high

---

## TC-03 · Hybrid Valuation (Complex Multi-Formula)

**Query:**
```
minimum of TTM EPS × 20 and 7-year average EPS × 25 above current price and ROE above 15%
```

**Expected parsed filters:**
| Metric | Op | Value |
|---|---|---|
| _graham_pe_hybrid | custom | `{ttmMult: 20, avgMult: 25}` |
| roe | gt | 0.15 |

**Expected behaviour:** Post-SQL filter: `price ≤ min(TTM_EPS × 20, 7Y_avg_EPS × 25)`  
This is the Benjamin Graham / Warren Buffett "ceiling price" formula.  
**Confidence level:** medium (custom formula, applied in app layer)

---

## TC-04 · Dividend Aristocrat

**Query:**
```
dividend yield above 3% and payout ratio below 60% and profit every year and market cap above 5000 crore sorted by dividend yield descending
```

**Expected parsed filters:**
| Metric | Op | Value |
|---|---|---|
| dividend_yield | gt | 0.03 |
| payout_ratio | lt | 0.60 |
| profit_consistent_5y | eq | true |
| market_cap_cr | gt | 5000 |

**Expected sort:** dividend_yield DESC  
**Expected results:** ~10–30 stocks (Coal India, ITC, ONGC likely to appear)  
**Confidence level:** high

---

## TC-05 · Sector-Specific with Multiple Periods

**Query:**
```
in IT sector and ROE above 25% and revenue CAGR above 20% for 3 years and net profit margin above 18% and debt free
```

**Expected parsed filters:**
| Metric | Op | Value |
|---|---|---|
| sector | eq | 'IT' |
| roe | gt | 0.25 |
| rev_cagr_3y | gt | 0.20 |
| npm | gt | 0.18 |
| zero_debt | eq | true |

**Expected results:** ~3–8 IT stocks  
**Edge case:** "debt free" → `zero_debt = true` (boolean filter)  
**Confidence level:** high

---

## TC-06 · Midcap Growth Hunt

**Query:**
```
market cap between 2000 and 20000 crore and PAT CAGR above 25% for 5 years and ROE above 20% and PE below 30
```

**Expected parsed filters:**
| Metric | Op | Value |
|---|---|---|
| market_cap_cr | gte | 2000 |
| market_cap_cr | lte | 20000 |
| pat_cagr_5y | gt | 0.25 |
| roe | gt | 0.20 |
| pe | lt | 30 |

**Edge case:** "between X and Y" syntax → two separate gte/lte filters on same metric  
**Expected results:** ~10–30 mid-cap growth stocks  
**Confidence level:** high

---

## TC-07 · Quality + Low Valuation (Buffett-Style)

**Query:**
```
ROE above 20% for last 5 years and ROCE above 25% and operating margin above 20% and PE below 25 and debt to equity below 0.3
```

**Expected parsed filters:**
| Metric | Op | Value |
|---|---|---|
| roe (or avg_roe_5y) | gt | 0.20 |
| roce | gt | 0.25 |
| opm | gt | 0.20 |
| pe | lt | 25 |
| de_ratio | lt | 0.30 |

**Note:** "for last 5 years" modifier applied to ROE → parser should try `avg_roe_5y` first, fall back to `roe`  
**Expected results:** ~5–15 stocks  
**Confidence level:** high

---

## TC-08 · FCF-Focused Screen

**Query:**
```
FCF yield above 5% and FCF margin above 10% and revenue CAGR above 10% for 7 years and market cap above 1000 crore
```

**Expected parsed filters:**
| Metric | Op | Value |
|---|---|---|
| fcf_yield | gt | 0.05 |
| fcf_margin | gt | 0.10 |
| rev_cagr_7y | gt | 0.10 |
| market_cap_cr | gt | 1000 |

**Edge case:** 7-year CAGR → `rev_cagr_7y` (not the default 5y)  
**Expected results:** ~10–20 capital-efficient businesses  
**Confidence level:** high

---

## TC-09 · Nifty 50 Safety Screen

**Query:**
```
in nifty50 and ROCE above 15% and net profit margin above 12% and dividend yield above 1.5% top 10 by market cap
```

**Expected parsed filters:**
| Metric | Op | Value |
|---|---|---|
| nifty50 | eq | true |
| roce | gt | 0.15 |
| npm | gt | 0.12 |
| dividend_yield | gt | 0.015 |

**Expected sort:** market_cap_cr DESC  
**Expected limit:** 10  
**Expected results:** exactly 10 (or fewer if less match), all Nifty 50 constituents  
**Confidence level:** high

---

## TC-10 · 10-Year Long-Term Compounder

**Query:**
```
10 year revenue CAGR above 12% and 10 year PAT CAGR above 15% and current ratio above 1.5 and interest coverage above 5 and ROCE above 20%
```

**Expected parsed filters:**
| Metric | Op | Value |
|---|---|---|
| rev_cagr_10y | gt | 0.12 |
| pat_cagr_10y | gt | 0.15 |
| current_ratio | gt | 1.5 |
| interest_coverage | gt | 5 |
| roce | gt | 0.20 |

**Edge case:** Very long period → `rev_cagr_10y` and `pat_cagr_10y`; only companies with 10+ years of data qualify  
**Expected results:** ~5–15 (data availability limits this screen more than the filters)  
**Confidence level:** high

---

## AI Refine Test Cases

| Original Query | Refinement Instruction | Expected Refined Query |
|---|---|---|
| `ROCE above 20% and debt to equity below 0.5` | "add a large-cap filter" | `…and market cap above 20000 crore` |
| `dividend yield above 2%` | "make it small cap only" | `…and market cap below 5000 crore` |
| `PE below 20 and ROE above 15%` | "add zero debt requirement" | `…and zero debt` |
| `ROE above 15% and ROCE above 20%` | "make stricter — only top quality" | thresholds increase ~5% each |

---

## Autocomplete Trigger Tests

| User types | Expected top suggestions |
|---|---|
| `ROCE` | "ROCE above" |
| `revenue` | "Revenue CAGR above", "Revenue CAGR above ... for 5 years" |
| `consis` | "consistent profit" |
| `graham` | "Price below Graham Number" |
| `and div` | "Dividend Yield above" |
| `top` | "top 20", "top 50" |
| `sector` | "in Banking", "in IT", "in FMCG" |

---

## Edge Cases to Validate

1. **Percentage with `%` symbol:** `ROCE above 20%` → parse as 0.20 ✓
2. **Percentage without `%`:** `ROCE above 20` → also parse as 0.20 (auto-detect percentage metric) ✓
3. **Already decimal:** `ROE above 0.15` → parse as 0.15 ✓
4. **Large numbers:** `market cap above 1 lakh crore` → 100000 Cr ✓
5. **Crore abbreviation:** `market cap above 5000 cr` → 5000 ✓
6. **Zero-debt synonym:** `debt free`, `no debt`, `zero debt` → all → `zero_debt = true` ✓
7. **Ambiguous "for 5 years":** Only applies to CAGR/growth metrics; ignored for ratios like ROE ✓
8. **No filters parsed:** Returns `confidence: low`; show fallback UI suggesting templates ✓
9. **Very long query:** 2000+ char limit enforced at API level ✓
10. **SQL injection in query:** All values pass through parameterised queries; metric whitelist prevents column injection ✓
