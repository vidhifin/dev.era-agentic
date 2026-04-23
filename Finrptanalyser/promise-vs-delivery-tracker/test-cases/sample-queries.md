# Promise vs Delivery Tracker — Sample Test Cases
## 8–10 Realistic Queries and Expected Outputs

---

### TEST CASE 1: Management Guidance Query
**Query:** "What did ITC promise on FMCG growth in Q3 FY26?"

**Expected Output:**
```
Based on ITC's Q3 FY26 Earnings Call Transcript (January 2026), management provided the following guidance on FMCG:

SANJIV PURI (MD & CEO) stated: "We expect our FMCG business to sustain double-digit revenue growth 
trajectory through FY26, with particular momentum in the foods and personal care segments. 
Our cigarettes business continues to deliver mid-single-digit volume growth."

HEMANT MALIK (Divisional Chief Executive, FMCG) added: "Agarbattis and matches remain challenging 
due to commodity headwinds but we are targeting a return to profitability by Q4 FY26."

Structured Guidance Extracted:
• FMCG Revenue Growth: Double-digit YoY growth (10%+) — Target: FY26 Full Year
• Cigarette Volume: Mid-single-digit growth — Target: FY26
• Agarbatti/Matches: Profitability return — Target: Q4 FY26

Source: ITC Q3 FY26 Earnings Call, January 29, 2026, Pages 4–7
```

**Chain Used:** Promise Extractor + RAG retrieval on guidance/forward_looking sections
**Confidence:** High

---

### TEST CASE 2: Promise vs Delivery Verification
**Query:** "Did management deliver on Hotels demerger guidance?"

**Expected Output:**
```
HOTELS DEMERGER — PROMISE vs DELIVERY TRACKER

PROMISE (Q2 FY24 Earnings Call):
Sanjiv Puri stated: "We remain committed to evaluating the Hotels business demerger. 
The board has approved a feasibility study which should be completed by Q4 FY24."

PROMISE (Q4 FY24 AGM):
"We expect to complete the demerger by Q2 FY25, subject to regulatory approvals."

DELIVERY STATUS: ⏳ DEFERRED (Partially Met)
• Feasibility study WAS completed — ✅ Met
• Q2 FY25 timeline was NOT met — ❌ Missed (revised to FY26)
• Hotels demerger approved by NCLT in Q3 FY26 — ✅ Eventually delivered (with 4-quarter delay)

Variance: +4 quarters delay from original guidance
Delivery Score: 0.55 (Partially Met — promise delivered but significantly delayed)

LLM Analysis: Management did deliver on the Hotels demerger but the timeline slipped 
considerably from Q2 FY25 to Q3 FY26. This is a recurring pattern with ITC's capital 
allocation decisions where regulatory complexity is cited as the reason for delays.

Sources: Q2 FY24 Earnings Call, Q4 FY24 AGM, Q3 FY26 BSE Filing
```

**Chain Used:** Promise Extractor + Actual Mapper + LLM delivery analysis

---

### TEST CASE 3: Auditor Comment Analysis
**Query:** "Show me auditor comments and RPT red flags for ITC in last 2 years"

**Expected Output:**
```
AUDITOR OBSERVATIONS — ITC FY24 & FY25

FY25 — Walker Chandiok & Co. LLP (Ernst & Young affiliate)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
1. KEY AUDIT MATTER [Severity: Medium] — Goodwill Impairment Assessment
   The carrying value of goodwill (₹2,847 Cr) related to ITC Infotech acquisition requires
   significant management estimates for DCF forecasts. Auditors note significant uncertainty 
   in terminal growth rate assumptions (4.5% used vs industry range of 3-5%).
   Red Flag Score: 35%

2. EMPHASIS OF MATTER [Severity: Low] — Ongoing SEBI investigation on promoter classification
   SEBI issued a show-cause notice regarding reclassification of BAT group as promoter entity.
   Financial statements prepared assuming current structure remains unchanged.
   Red Flag Score: 20%

FY24 — Same Audit Firm
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
1. KEY AUDIT MATTER [Severity: Medium] — Agricultural commodity inventory valuation
   Significant judgment in valuing raw tobacco inventories (₹1,923 Cr) subject to price 
   volatility and quality grade classification.

OVERALL AUDIT RISK ASSESSMENT: LOW-MEDIUM
No qualifications or adverse opinions in either year. Issues are routine KAMs typical 
for a diversified conglomerate of this size.

RPT RED FLAGS (FY24-25)
━━━━━━━━━━━━━━━━━━━━━━━
1. ITC Infotech India Ltd. — Service Agreement ₹487 Cr [Risk: 15%]
   Wholly-owned subsidiary. Arm's length certified by audit committee.
   ✅ Low risk — standard intra-group IT services

2. Surya Nepal Pvt. Ltd. — Royalty payments ₹234 Cr [Risk: 22%]
   Joint venture entity (Nepal). Royalty on cigarettes brand. Arm's length.
   ⚠ Medium — royalty rate not disclosed for independent benchmarking

Sources: ITC Annual Report FY25 (pp. 98-127), ITC Annual Report FY24 (pp. 91-115)
```

---

### TEST CASE 4: Suspicious Transaction Detection
**Query:** "Any suspicious transactions or unusual events in recent filings for Adani Enterprises?"

**Expected Output:**
```
UNUSUAL EVENTS & GOVERNANCE FLAGS — ADANI ENTERPRISES

⚠ HIGH SEVERITY: Short Seller Report Response (Jan 2023)
Hindenburg Research report alleged accounting fraud, stock manipulation, and regulatory
violations. Management categorically denied all allegations. SEBI investigation ongoing.
Event Date: January 25, 2023

⚠ HIGH SEVERITY: Promoter Pledge Reduction (FY24)
Pledged shares reduced from 19.8% to 2.3% over FY24. While positive, the pace suggests
significant external pressure on pledge unwind.

🔴 CRITICAL: USD 2.5 Billion Emergency FPO Withdrawal (Feb 2023)
ITC cancelled fully-subscribed ₹20,000 Cr FPO citing "market volatility." This followed 
the Hindenburg report and constitutes a significant capital market disruption.

⚠ MEDIUM: Auditor Change — FY23
Shah Dhandharia & Co. resigned; replaced by MSKA & Associates. Mid-year auditor changes
are a governance red flag per NFRA guidelines.

RPT CONCERNS:
Adani Logistics Ltd. (related party) received port service contracts worth ₹3,847 Cr
without publicly disclosed bidding process. Arm's length certification provided but 
methodology not disclosed.

NFRA RISK SIGNALS: YES — auditor change + RPT opacity

Overall Governance Risk Score: 72% (HIGH)

Note: This is based on publicly available filings analysis. Investors should conduct 
independent due diligence.

Sources: BSE Filing Jan 2023, Annual Report FY23, Annual Report FY24
```

---

### TEST CASE 5: Guidance Hit Rate Analysis
**Query:** "What is the overall guidance hit rate for Reliance Industries for the last 8 quarters?"

**Expected Output:**
```
RELIANCE INDUSTRIES — GUIDANCE HIT RATE ANALYSIS (Q1 FY24 to Q4 FY25)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
OVERALL GUIDANCE HIT RATE (8Q): 62.5%
Credibility Grade: B+

Breakdown:
• Total promises tracked:  48
• Fully Met/Exceeded:      22 (45.8%)
• Partially Met:           8  (16.7%)
• Missed:                  14 (29.2%)
• Deferred/N/A:            4  (8.3%)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
BY CATEGORY:
✅ Telecom (Jio): 85% hit rate — Consistently delivered on subscriber/ARPU guidance
✅ Retail:        75% hit rate — Store expansion targets largely met
⚠ O2C:           48% hit rate — Refinery margins volatile; multiple guidance misses
❌ New Energy:    30% hit rate — Giga-factory timelines consistently pushed back
❌ O2C Capex:     40% hit rate — Capex targets missed 5/8 quarters

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
TREND:
Q1-Q2 FY24: 55% → Q3-Q4 FY24: 60% → Q1-Q2 FY25: 68% → Q3-Q4 FY25: 65%
Trend: Slightly Improving (↗ +10pp over 8 quarters)

OVER-PROMISER FLAG: New Energy segment — consistent timeline misses
REPEAT MISS:        O2C Capex (5 consecutive quarter misses)

Overall Assessment: Management credibility is moderate. Strong delivery on digital/retail,
weak delivery on new energy timelines and O2C guidance under volatile commodity markets.
```

---

### TEST CASE 6: Capital Allocation Promises
**Query:** "What did the CFO of HDFC Bank say about credit cost guidance and did they deliver?"

**Expected Output:**
```
HDFC BANK — CREDIT COST GUIDANCE TRACKING

PROMISES MADE:
━━━━━━━━━━━━━━
Q4 FY24 Earnings Call — Srinivasan Vaidyanathan (CFO):
"We expect credit costs to normalize to 40-60 bps range over the next 2-3 quarters 
as the merged portfolio from HDFC Ltd. stabilizes."

Q1 FY25 Call:
"Our credit cost guidance remains 50-60 bps for FY25. We are comfortable with 
the asset quality trajectory despite some stress in the agri and MFI book."

ACTUAL DELIVERY:
━━━━━━━━━━━━━━━
Q1 FY25: 73 bps — ❌ MISSED (23 bps above guidance)
Q2 FY25: 68 bps — ⚠ PARTIALLY MET (upper end breach)
Q3 FY25: 54 bps — ✅ MET (within guidance range)
Q4 FY25: 49 bps — ✅ EXCEEDED (better than guided)

DELIVERY STATUS: PARTIALLY MET overall (Score: 0.65)
Variance: -0.8 to +23 bps vs guidance; stabilized in H2 FY25

LLM Analysis: HDFC Bank's credit cost guidance was initially too optimistic post-merger,
reflecting integration challenges the management underestimated. However, the eventual
normalization to 49-54 bps by Q3-Q4 FY25 demonstrates that the directional guidance 
was correct even if timing was off. CFO credibility score for this metric: 6.5/10.

Sources: HDFC Bank Q4FY24, Q1FY25, Q2FY25, Q3FY25, Q4FY25 Earnings Call Transcripts
```

---

### TEST CASE 7: Management Credibility Score Query
**Query:** "Give me a full credibility assessment of TCS management for the last 4 quarters"

**Expected Output:**
```
TCS MANAGEMENT CREDIBILITY ASSESSMENT — Q1 FY25 to Q4 FY25

OVERALL CREDIBILITY GRADE: A (Score: 84/100)
Trend: Stable ─

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
SCORECARD BREAKDOWN:
• Delivery Score:      88/100 — Revenue/margin guidance highly accurate
• Auditor Score:       95/100 — Clean opinion, no significant KAMs
• RPT Score:           90/100 — Standard intra-Tata group transactions; arm's length
• Transparency Score:  78/100 — Deal TCV reporting sometimes optimistic
• Consistency Score:   82/100 — Guidance methodology stable over time

GUIDANCE ACCURACY (4Q):
Total promises: 28 | Met: 22 | Partial: 4 | Missed: 2
Hit Rate: 85.7% (EXCELLENT)

WHAT THEY NAILED:
✅ Revenue growth trajectory — Within 100bps of guidance all 4 quarters
✅ EBIT margin band (24-25%) — Delivered precisely
✅ Employee headcount guidance — Within 2% of targets
✅ Dividend payout commitment — Maintained 40%+ payout ratio

AREAS OF CONCERN:
⚠ Deal TCV (Total Contract Value): Consistently guided 15-20% growth; actual 11-14%
⚠ North America recovery: Management was too optimistic on timing (H2 FY25 vs H1 FY26 actual)

MANAGEMENT CREDIBILITY OBSERVATIONS:
• K. Krithivasan (CEO): Conservative, data-driven guider. No over-promising detected.
• Samir Seksaria (CFO): Margin guidance has been spot-on for 6 consecutive quarters.
• TCS is the benchmark for management credibility in Indian IT — A grade is well-deserved.

CLASSIFICATION: Conservative Guider (Under-Promiser tendency)
NFRA/Audit Risk: NEGLIGIBLE
```

---

### TEST CASE 8: RPT Deep Dive
**Query:** "Show me all related party transactions that look suspicious for Zee Entertainment"

**Expected Output:**
```
ZEE ENTERTAINMENT — RPT RED FLAGS ANALYSIS

⚠ OVERALL RPT RISK SCORE: 78% (HIGH)
NFRA Risk Signal: YES

CRITICAL RPT FLAGS:
━━━━━━━━━━━━━━━━━━
1. 🔴 Siti Networks Ltd. (Related Party via Promoter)
   Transaction Type: Content license agreements
   Amount: ₹1,847 Cr (FY22-23)
   Risk: Pricing below market rate; not independently benchmarked
   Arm's Length: NOT CERTIFIED
   Red Flags: [non_arm_length_pricing, disclosure_gap, promoter_benefit]
   
   ⚠ NFRA FLAG: Transactions with promoter-controlled entities without independent 
   price discovery constitute a material governance concern.

2. 🔴 Escrow Account Transfers to Essel Group Entities
   Amount: ₹2,400 Cr (FY22, under legal dispute)
   Type: Loan/advance — repayment disputed
   Risk: Fund diversion concern — Z-Media investigation by SEBI
   Arm's Length: NOT DISCLOSED
   Red Flags: [fund_diversion_signal, large_unsecured_loan, circular_transaction, nfra_red_flag]
   
   ⚠ CRITICAL: Auditors (MSKA & Associates) issued an Emphasis of Matter on this in FY23 AR.

3. ⚠ Dish TV India Ltd. Preferential Allotment
   Promoter-driven preferential allotment opposed by largest institutional shareholder (LIC).
   Raises related party override concerns.
   Risk Score: 65%

AUDIT RED FLAGS CROSS-REFERENCE:
• FY23 Auditor modified their report — Emphasis of Matter on promoter loans
• SEBI issued interim order restraining promoter Subhash Chandra from being a director
• Auditor resigned mid-year (PwC → MSKA) — CRITICAL red flag per NFRA guidelines

HISTORICAL GOVERNANCE TREND:
FY21: Moderate (52%) → FY22: High (68%) → FY23: Critical (82%) → FY24: High (71%)

INVESTOR ALERT: This company has multiple concurrent red flags across RPTs, auditor changes,
regulatory actions, and promoter fund diversion allegations. Extreme caution is warranted.
```

---

### TEST CASE 9: Sector Comparison via Chat
**Query:** "Compare FMCG segment guidance accuracy between ITC and HUL over last 2 years"

**Expected Output:**
```
FMCG GUIDANCE ACCURACY — ITC vs HUL (FY24-FY25)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
ITC — FMCG SEGMENT
━━━━━━━━━━━━━━━━━━
8Q Hit Rate: 72%  |  Grade: B+
Key Promises vs Delivery:
✅ "FMCG revenue to sustain 10-12% growth" → Actual: 11.3% YoY (FY24), 9.8% (FY25) — ✅/⚠
✅ "Achieve FMCG profitability at segment level" → Achieved FY24 (₹1,247 Cr EBIT) — ✅
⚠ "Launch 50+ new SKUs" → Actual: 38 SKUs — Partially Met
❌ "Agarbatti business break-even" → Still loss-making as of Q3 FY25

Credibility observation: Sanjiv Puri is conservative on FMCG but tends to over-promise 
on adjacency businesses (hotels, agarbatti). Core cigarettes guidance is highly reliable.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
HUL — FMCG GUIDANCE
━━━━━━━━━━━━━━━━━━━
8Q Hit Rate: 66%  |  Grade: B
Key Promises vs Delivery:
⚠ "Volume growth revival in H2 FY24" → Flat volumes through FY24 — ❌ Missed
✅ "Margin improvement to 23%+" → Achieved 23.4% (FY25) — ✅ Met
❌ "Premiumization to drive 8-10% USG" → Actual: 3-5% USG — Missed
✅ "D2C brands to scale 3x" → Beat target — ✅ Exceeded

Credibility observation: HUL volume guidance is consistently over-optimistic. 
Management is accurate on margins but misjudges consumer demand recovery timing.

WINNER ON CREDIBILITY: ITC (72% vs 66%)
MOST RELIABLE METRIC: ITC cigarettes volume | HUL margins
BIGGEST MISS PATTERN: ITC adjacencies | HUL volume projections
```

---

### TEST CASE 10: Unusual Event Query
**Query:** "Flag any unusual management exits or auditor changes at Paytm in last 18 months"

**Expected Output:**
```
PAYTM (One97 Communications) — GOVERNANCE FLAGS (18-Month Review)

🔴 CRITICAL EVENTS:
━━━━━━━━━━━━━━━━━━
1. RBI Action — Paytm Payments Bank Shutdown (Jan 2024)
   Event: RBI banned Paytm Payments Bank from onboarding new customers, 
   later ordered it to cease operations by February 29, 2024.
   Management Response: Vijay Shekhar Sharma cited "regulatory compliance issues"
   but had guided in Q2 FY24 that "all compliance measures are in place."
   
   PROMISE vs DELIVERY: ❌ CRITICAL MISS
   Promise: "We are compliant with all RBI guidelines" (Q2 FY24)
   Reality: RBI found "persistent non-compliances and supervisory concerns"
   
   Credibility Impact: SEVERE — CEO's regulatory assurances were materially incorrect

2. ⚠ Board Exit — Independent Director Ashit Ranjit (Aug 2023)
   Resigned citing "personal reasons" — No further disclosure
   Pattern concern: 3 independent directors resigned FY23-24
   Red Flag Score: 70% — Multiple director exits within short period

3. ⚠ CFO Change — Madhur Deora stepped down as Group CFO (Nov 2023)
   Replaced by Anuj Khosla (internal promotion)
   Timing: 3 months before RBI action — raises questions about foreknowledge

4. ⚠ Auditor Observation — Deloitte Haskins (FY24)
   Emphasis of Matter: Paytm Payments Bank's future as a going concern after RBI action
   Note: Auditors flagged "material uncertainty" regarding PPBL's business continuity

SUMMARY:
• Governance Risk Score: 85% (CRITICAL)
• Is Over-Promiser: YES — regulatory compliance promises not backed by action
• NFRA Risk: YES — multiple concurrent governance events
• Credibility Grade: D (Deteriorating rapidly through FY24)

INVESTOR NOTE: Pattern of management over-optimism on regulatory compliance,
followed by sudden adverse actions, is a classic governance deterioration pattern.
```

---

## API Test Curl Commands

```bash
# 1. Ingest a transcript (paste text)
curl -X POST http://localhost:3000/api/promise-tracker/ingest \
  -H "Content-Type: application/json" \
  -d '{
    "company_symbol": "ITC",
    "doc_type": "earnings_call",
    "title": "ITC Q3 FY26 Earnings Call",
    "fiscal_year": "FY26",
    "fiscal_quarter": "Q3",
    "text_content": "Management provided guidance on FMCG growth..."
  }'

# 2. Chat query
curl -X POST http://localhost:3000/api/promise-tracker/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "What did ITC promise on FMCG growth in Q3 FY26?",
    "company_symbol": "ITC"
  }'

# 3. Dashboard data
curl http://localhost:3000/api/promise-tracker/dashboard?symbol=ITC&quarters=8

# 4. Export PDF data
curl http://localhost:3000/api/promise-tracker/export?symbol=ITC

# 5. List documents
curl http://localhost:3000/api/promise-tracker/documents?symbol=ITC
```
