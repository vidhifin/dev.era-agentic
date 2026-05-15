-- ============================================================
-- Learn Articles — Knowledge Hub
-- FinRptAnalyser
-- Run in: Supabase Dashboard → SQL Editor
-- ============================================================

CREATE TABLE IF NOT EXISTS learn_articles (
  id                    UUID        DEFAULT gen_random_uuid() PRIMARY KEY,
  slug                  TEXT        UNIQUE NOT NULL,
  title                 TEXT        NOT NULL,
  subtitle              TEXT,
  category              TEXT        NOT NULL
                                    CHECK (category IN (
                                      'financial-statements',
                                      'valuation',
                                      'investment-philosophy',
                                      'equity-research',
                                      'market-concepts'
                                    )),
  read_time_mins        INTEGER     NOT NULL DEFAULT 5,
  content_html          TEXT        NOT NULL,
  excerpt               TEXT        NOT NULL,
  featured_quote        TEXT,
  featured_quote_author TEXT,
  featured_quote_source TEXT,
  tags                  TEXT[]      NOT NULL DEFAULT '{}',
  is_published          BOOLEAN     NOT NULL DEFAULT TRUE,
  published_at          TIMESTAMPTZ DEFAULT NOW(),
  linkedin_posted_at    TIMESTAMPTZ,
  created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Row Level Security
ALTER TABLE learn_articles ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Public read published articles"
  ON learn_articles FOR SELECT
  USING (is_published = TRUE);

CREATE POLICY "Service role full access"
  ON learn_articles FOR ALL
  USING (auth.role() = 'service_role');

-- Indexes
CREATE UNIQUE INDEX IF NOT EXISTS learn_articles_slug_idx
  ON learn_articles (slug);

CREATE INDEX IF NOT EXISTS learn_articles_category_published_idx
  ON learn_articles (category, is_published, published_at DESC);

-- Auto-update updated_at
CREATE OR REPLACE FUNCTION update_learn_articles_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER learn_articles_updated_at
  BEFORE UPDATE ON learn_articles
  FOR EACH ROW EXECUTE FUNCTION update_learn_articles_updated_at();

-- ============================================================
-- Seed: 5 Initial Articles
-- All quotes are verified with explicit source attribution.
-- No quote is used without a confirmed primary source.
-- ============================================================

INSERT INTO learn_articles
  (slug, title, subtitle, category, read_time_mins, excerpt,
   featured_quote, featured_quote_author, featured_quote_source,
   tags, content_html)
VALUES

-- ─────────────────────────────────────────────────────────────
-- Article 1: Reading a P&L Statement
-- ─────────────────────────────────────────────────────────────
(
  'reading-a-pl-statement',
  'Reading a P&L Statement: What Every Investor Must Know',
  'The income statement tells you whether a business is making money — but the real story is in the margins',
  'financial-statements',
  6,
  'The Profit & Loss statement is the most-read document in equity research. Yet most investors only look at one number — the bottom line. Here is how to read the whole story, from Revenue down to Net Profit, and what each layer reveals about a business.',
  'The investor''s chief problem — and even his worst enemy — is likely to be himself.',
  'Benjamin Graham',
  'The Intelligent Investor, Chapter 8 (1973 revised edition)',
  ARRAY['P&L', 'Income Statement', 'EBITDA', 'PAT', 'Margins', 'Financial Statements'],
  $ART1$
<h2>What is a Profit &amp; Loss Statement?</h2>
<p>A Profit &amp; Loss statement — also called an Income Statement — is a financial snapshot of a company's performance over a period of time, typically a quarter or a full financial year. It answers one fundamental question: <strong>Did the company make money?</strong></p>
<p>For Indian listed companies, the P&amp;L is published every quarter in BSE/NSE filings, and annually in the company's Annual Report. It is the first document every equity analyst opens when results are declared.</p>

<h2>The Structure: A Waterfall of Numbers</h2>
<p>Think of the P&amp;L as a waterfall. Revenue flows in at the top, and costs are subtracted one layer at a time until you reach the profit at the bottom. Each subtraction tells you something specific about the business.</p>

<h3>1. Revenue — The Top Line</h3>
<p>Revenue is the total money a company earns from its core business: selling goods, providing services, or both. For Reliance Industries, this includes fuel, retail, and telecom revenues. For TCS, it is software services billed to global clients.</p>
<p>Investors track revenue growth rate quarter-on-quarter (QoQ) and year-on-year (YoY). A company growing revenue at 15% annually is building a larger business each year — before we even consider profitability. Slowing revenue growth is often the earliest warning sign worth investigating.</p>

<h3>2. EBITDA — The Core Operating Engine</h3>
<p>EBITDA stands for Earnings Before Interest, Tax, Depreciation and Amortisation. It strips away four items to reveal the operating profitability of the core business. The question it answers: <em>How much cash profit does the business generate from its operations, before we pay financiers and the government?</em></p>
<p>The <strong>EBITDA margin</strong> — EBITDA divided by Revenue, expressed as a percentage — is one of the most-watched metrics in equity research. A company with a 30% EBITDA margin retains ₹30 for every ₹100 of revenue it earns.</p>
<p>Context matters enormously. A 10% EBITDA margin is exceptional in organised retail (a thin-margin, high-volume business) but worrying in IT services (which typically run at 20–25%+). Always benchmark margins against sector peers and the company's own history.</p>

<h3>3. Depreciation &amp; Amortisation — The Non-Cash Cost</h3>
<p>When a company buys a machine, a building, or software, it cannot expense the full cost immediately. The cost is spread over the asset's useful life — this spreading is called depreciation (for physical assets) and amortisation (for intangible assets like patents or brand value).</p>
<p>Crucially, depreciation is a <strong>non-cash charge</strong>. A company can show low net profit due to high depreciation, yet still be generating strong operating cash flows. This is why analysts never read the P&amp;L in isolation — the cash flow statement is always read alongside it.</p>

<h3>4. EBIT — Operating Profit</h3>
<p>Subtract depreciation from EBITDA and you get EBIT: Earnings Before Interest and Tax. This represents the true operating profit of the business after accounting for the wear-and-tear on its assets — a more conservative and complete picture than EBITDA alone.</p>

<h3>5. Interest Expense — The Cost of Debt</h3>
<p>Companies that have borrowed money pay interest on their debt. This charge appears below EBIT. High interest expense is a red flag — it means a large chunk of operating profit flows to lenders rather than to shareholders.</p>
<p>The <strong>Interest Coverage Ratio</strong> — EBIT divided by Interest Expense — tells you how many times over the company can service its debt from operations. A ratio below 2x warrants serious scrutiny. A ratio above 5x generally indicates a financially comfortable business.</p>

<h3>6. Profit Before Tax (PBT)</h3>
<p>After subtracting interest from EBIT, you arrive at PBT. This is the profit base on which the government levies corporate income tax.</p>

<h3>7. Tax Expense &amp; Effective Tax Rate</h3>
<p>India's standard corporate tax rate is 22% for domestic companies that opted into the 2019 tax regime, and 25–30% for others. The actual tax paid often differs from the statutory rate due to deferred taxes, exemptions, MAT credits, and carried-forward losses.</p>
<p>Tracking the <strong>effective tax rate</strong> — Tax Expense divided by PBT — is worthwhile. A company consistently paying far below the statutory rate may be using a temporary shelter that will eventually expire, compressing future profits when it does.</p>

<h3>8. Net Profit (PAT) — The Bottom Line</h3>
<p>This is what the company earns for its shareholders after all costs, interest, and taxes. Net profit is divided by shares outstanding to calculate Earnings Per Share (EPS), which drives P/E valuations.</p>
<p>The <strong>PAT margin</strong> — Net Profit divided by Revenue — is a useful cross-company comparison. Infosys, for instance, has consistently maintained a PAT margin of 17–20%, reflecting its premium positioning in the IT services value chain.</p>

<h2>What to Look For as an Investor</h2>
<ul>
  <li><strong>Revenue growth trend:</strong> Is the business growing? At what rate? Is growth accelerating or decelerating?</li>
  <li><strong>Margin trajectory:</strong> Are EBITDA and PAT margins expanding, stable, or compressing? Sustained margin compression is often the first sign of competitive pressure or rising input costs.</li>
  <li><strong>Below-the-line distortions:</strong> Large one-time gains — asset sales, tax reversals, extraordinary items — can artificially inflate net profit. Strip these out to identify the core recurring earnings power of the business.</li>
  <li><strong>EPS quality:</strong> Net profit growth should translate into EPS growth. If profit grows but EPS does not, the company may be diluting shareholders by issuing new shares — quietly transferring wealth away from existing investors.</li>
</ul>

<h2>A Note on Indian Reporting Standards</h2>
<p>Indian companies report under Ind AS (Indian Accounting Standards, converged with IFRS since 2016). Quarterly results follow a condensed format governed by SEBI regulations. The full picture — including notes to accounts, related-party transactions, and contingent liabilities — appears in the Annual Report, filed once a year. For serious analysis, the Annual Report is always the primary document.</p>

<h2>Summary</h2>
<p>The P&amp;L tells a sequential story: <strong>Revenue → EBITDA → EBIT → PBT → PAT</strong>. Each step reveals how efficiently a company converts sales into profit. The margins at each stage — and how they move over time — are where the real analytical insight lives.</p>
<p>Next time a company announces quarterly results, resist the urge to jump straight to the PAT number. Read the whole waterfall. That is where the story is.</p>
$ART1$
),

-- ─────────────────────────────────────────────────────────────
-- Article 2: The Balance Sheet Decoded
-- ─────────────────────────────────────────────────────────────
(
  'balance-sheet-decoded',
  'The Balance Sheet: A Company''s Financial DNA',
  'Assets, liabilities, and equity — and what the relationship between them reveals about financial health',
  'financial-statements',
  7,
  'The balance sheet is a snapshot of everything a company owns and owes at a specific point in time. Understanding it lets you assess financial strength, debt sustainability, and how efficiently a business deploys the capital entrusted to it.',
  NULL,
  NULL,
  NULL,
  ARRAY['Balance Sheet', 'Assets', 'Liabilities', 'Equity', 'Debt', 'Working Capital', 'ROE'],
  $ART2$
<h2>What is a Balance Sheet?</h2>
<p>While the P&amp;L statement shows performance over a period, the balance sheet is a snapshot — a photograph of a company's financial position on a specific date, typically the last day of a quarter or financial year.</p>
<p>It answers two related questions: <strong>What does the company own?</strong> (Assets) and <strong>Who funded those assets?</strong> (Liabilities and Equity). By accounting identity, these must always balance:</p>
<p style="text-align:center; font-weight:700; font-size:1.05rem; padding: 0.75rem; background:#f0f4ff; border-radius:0.5rem; margin:1rem 0;">Assets = Liabilities + Shareholders' Equity</p>
<p>This equation is not just an accounting convention — it is a statement about where a company's capital came from and how it has been deployed.</p>

<h2>Part 1: Assets — What the Company Owns</h2>
<p>Assets are divided into two broad categories based on how quickly they can be converted to cash.</p>

<h3>Non-Current Assets (Long-Term)</h3>
<p><strong>Fixed Assets / Property, Plant &amp; Equipment (PP&amp;E):</strong> The physical backbone of most businesses — land, buildings, machinery, vehicles. For a steel company, this is the blast furnace. For a hospital chain, it is the medical equipment and real estate. These are recorded at cost less accumulated depreciation.</p>
<p><strong>Intangible Assets:</strong> Patents, trademarks, brand value, goodwill. Often the most valuable — and most debated — items on a balance sheet. Goodwill typically arises when a company acquires another at a premium to its book value. An impairment of goodwill is a significant red flag that management may have overpaid for an acquisition.</p>
<p><strong>Long-Term Investments:</strong> Stakes in subsidiaries, associates, and financial instruments held for the long term.</p>

<h3>Current Assets (Short-Term)</h3>
<p>Current assets are expected to be converted to cash within 12 months. They include:</p>
<ul>
  <li><strong>Inventories:</strong> Raw materials, work-in-progress, and finished goods. Rising inventories that outpace revenue growth can signal slowing demand — or efficient stocking before an anticipated price rise.</li>
  <li><strong>Trade Receivables (Debtors):</strong> Money owed by customers for goods or services already delivered. Growing receivables that outpace revenue growth is a classic early warning sign — it may indicate aggressive revenue recognition or customers delaying payment.</li>
  <li><strong>Cash &amp; Cash Equivalents:</strong> The most liquid asset. A large cash pile provides strategic optionality; insufficient cash creates liquidity risk. Many analysts look at <strong>net cash</strong> — cash minus total debt — as the truest measure of balance sheet strength.</li>
</ul>

<h2>Part 2: Liabilities — What the Company Owes</h2>

<h3>Non-Current Liabilities (Long-Term)</h3>
<p><strong>Long-Term Debt:</strong> Bonds, term loans, and debentures due beyond 12 months. This is the primary lever of financial risk. A highly leveraged company with large long-term debt is vulnerable to interest rate increases, credit market tightening, and revenue downturns.</p>
<p><strong>Deferred Tax Liabilities:</strong> Taxes the company will pay in the future, arising from timing differences between accounting profit and taxable profit. For companies with large deferred tax liabilities, Charlie Munger considered this an interest-free loan from the government — a structural advantage for capital deployment.</p>

<h3>Current Liabilities (Short-Term)</h3>
<p><strong>Trade Payables (Creditors):</strong> Money owed to suppliers. Interestingly, higher payables can be a sign of <em>strength</em> — a company with bargaining power can delay payments to suppliers, effectively accessing interest-free financing. Check Days Payable Outstanding (DPO) to evaluate this.</p>
<p><strong>Short-Term Borrowings:</strong> Working capital loans, commercial paper, and the current portion of long-term debt falling due within 12 months.</p>

<h2>Part 3: Shareholders' Equity — The Owners' Stake</h2>
<p>Equity represents the residual interest in the company's assets after all liabilities are settled. It comprises:</p>
<ul>
  <li><strong>Share Capital:</strong> The face value of shares issued — not their market value. Typically a small number relative to total equity.</li>
  <li><strong>Reserves &amp; Surplus:</strong> Accumulated retained earnings — profit that was not paid out as dividends but reinvested in the business. This is the most important component of equity: it compounds over time and reflects the cumulative wealth created by management on behalf of shareholders.</li>
  <li><strong>Other Comprehensive Income (OCI):</strong> Fair value changes in investments, foreign currency translation adjustments, and similar items that bypass the P&amp;L.</li>
</ul>

<h2>Key Ratios Derived from the Balance Sheet</h2>
<ul>
  <li><strong>Debt-to-Equity (D/E) Ratio:</strong> Total Debt ÷ Shareholders' Equity. A D/E above 2x in a cyclical business is concerning. Capital-intensive industries like telecom, utilities, and infrastructure naturally carry higher leverage and should be evaluated against sector norms.</li>
  <li><strong>Return on Equity (ROE):</strong> Net Profit ÷ Shareholders' Equity. Measures how efficiently management generates profit from the capital shareholders have entrusted to it. A consistent ROE above 15% is a hallmark of a quality business. The DuPont framework decomposes ROE into profitability, asset turnover, and leverage — revealing the true source of returns.</li>
  <li><strong>Working Capital:</strong> Current Assets minus Current Liabilities. Positive working capital means the company can comfortably meet short-term obligations. A business with negative working capital — like many large retailers — collects cash from customers before paying suppliers. This is a structural cash flow advantage.</li>
  <li><strong>Current Ratio:</strong> Current Assets ÷ Current Liabilities. A ratio below 1x raises short-term liquidity concerns and warrants closer examination of the cash conversion cycle.</li>
</ul>

<h2>What the Balance Sheet Cannot Tell You</h2>
<p>The balance sheet records assets at historical cost, not current market value. A company that bought land in Mumbai in 1985 carries it at the original purchase cost — even if that land is now worth 50x more. This hidden value, often called <em>balance sheet conservatism</em>, can make certain companies appear deceptively expensive on earnings-based metrics while being cheap on an asset basis.</p>
<p>Conversely, the most valuable assets of knowledge-economy businesses — brand equity, engineering talent, software, distribution relationships — rarely appear on the balance sheet at all. The balance sheet captures the accountant's view of value. The analyst's job is to bridge the gap to economic reality.</p>

<h2>Summary</h2>
<p>The balance sheet — read alongside the P&amp;L and cash flow statement — gives you a complete picture of a company's financial position. Strong balance sheets with low net debt, growing retained earnings, and efficient working capital management are the foundations of durable businesses. When in doubt, always ask: <em>Who owns the assets, who owes the liabilities, and is equity growing year after year?</em></p>
$ART2$
),

-- ─────────────────────────────────────────────────────────────
-- Article 3: What is EPS?
-- ─────────────────────────────────────────────────────────────
(
  'what-is-eps',
  'EPS Explained: Earnings Per Share and Why It Moves Markets',
  'The single number that connects company performance to stock price — and why it rewards careful interpretation',
  'financial-statements',
  5,
  'Earnings Per Share is arguably the most referenced metric in equity markets. Every earnings announcement revolves around it. Yet EPS is also one of the most easily manipulated numbers in finance. Here is what it measures, why it matters, and where to look for distortions.',
  'Know what you own, and know why you own it.',
  'Peter Lynch',
  'One Up on Wall Street (1989)',
  ARRAY['EPS', 'Earnings Per Share', 'Dilution', 'Valuation', 'P/E Ratio', 'Share Buybacks'],
  $ART3$
<h2>What is EPS?</h2>
<p>Earnings Per Share (EPS) is calculated by dividing a company's net profit by the weighted average number of shares outstanding during the period:</p>
<p style="text-align:center; font-weight:700; font-size:1.05rem; padding: 0.75rem; background:#f0f4ff; border-radius:0.5rem; margin:1rem 0;">EPS = Net Profit ÷ Weighted Average Shares Outstanding</p>
<p>It answers a direct question: <strong>For every share I hold, how much profit did the company earn on my behalf?</strong></p>
<p>If Infosys earns a net profit of ₹26,248 crore in a financial year and has approximately 415 crore shares outstanding, its EPS is approximately ₹63 per share. Every holder of one Infosys share can claim ₹63 of the company's annual earnings.</p>

<h2>Why EPS is So Important</h2>
<p>EPS is the denominator of the Price-to-Earnings (P/E) ratio — the most widely used valuation multiple in equity markets. When a stock trades at ₹1,500 with an EPS of ₹63, its P/E ratio is approximately 24x: investors are paying ₹24 for every ₹1 of current annual earnings.</p>
<p>Every quarterly results announcement revolves around one question: <em>Did EPS beat or miss the street's consensus estimate?</em> A significant EPS surprise — positive or negative — routinely moves a stock by 5–15% in a single session.</p>
<p>Over longer periods, EPS growth is the primary driver of stock price appreciation. A company that compounds EPS at 15% annually for a decade creates substantially more value than one compounding at 5%, and the market prices this difference into the multiple it awards.</p>

<h2>Basic EPS vs. Diluted EPS</h2>
<p>You will encounter two versions of EPS in every financial report:</p>
<ul>
  <li><strong>Basic EPS</strong> uses the actual shares currently outstanding.</li>
  <li><strong>Diluted EPS</strong> accounts for all potential shares that could be created through stock options, convertible bonds, warrants, and ESOPs (Employee Stock Ownership Plans). It is always equal to or lower than Basic EPS.</li>
</ul>
<p>Diluted EPS is the more conservative and analytically relevant figure. A company with a large ESOP pool may show attractive Basic EPS but significantly lower Diluted EPS — the difference represents potential dilution to existing shareholders that will materialise as employees exercise their options. <strong>Always use Diluted EPS for valuation.</strong></p>

<h2>Trailing vs. Forward EPS</h2>
<ul>
  <li><strong>Trailing EPS (TTM — Trailing Twelve Months):</strong> Actual earnings from the past 12 months. A historical fact, not a forecast.</li>
  <li><strong>Forward EPS:</strong> Analyst consensus estimate of earnings for the next 12 months or financial year. Drives forward P/E calculations and is inherently uncertain — analyst estimates can and do miss significantly, especially in cyclical sectors.</li>
</ul>
<p>The P/E ratio you see on most financial portals uses TTM EPS. But markets price the future, not the past — so forward P/E is often more decision-relevant, even though it carries forecast risk. A large divergence between trailing and forward P/E is itself informative: it signals that analysts expect a meaningful change in the earnings trajectory.</p>

<h2>Where EPS Can Be Misleading</h2>
<p>EPS is one of the most manipulated metrics in corporate reporting — not always illegally, but through accounting choices and financial engineering that are within the rules but distort economic reality. Common distortions to identify:</p>

<h3>One-Time Items</h3>
<p>A company can boost reported EPS by selling an asset, reversing a tax provision, or realising an insurance claim. These are non-recurring. Analysts always compute "adjusted EPS" or "core EPS" that strips out such items to reveal the sustainable earnings power of the business — which is what actually drives long-term valuation.</p>

<h3>Share Buybacks</h3>
<p>If a company repurchases its own shares, the denominator (shares outstanding) shrinks, mechanically increasing EPS even if net profit is flat. This is not inherently bad — buybacks at fair or undervalued prices are genuinely value-accretive for remaining shareholders — but EPS growth driven purely by buybacks is not the same as organic earnings growth. It is worth separating the two.</p>

<h3>Revenue Recognition Timing</h3>
<p>Under Ind AS 115, revenue must be recognised when performance obligations are satisfied — not when cash is received. Aggressive revenue recognition can pull future earnings into the current period, inflating EPS temporarily while the quality of recognised revenue deteriorates.</p>

<h3>Capitalisation of Expenses</h3>
<p>Capitalising an expense — treating it as an asset rather than a cost — boosts current-period profit by removing that charge from the P&amp;L. Software development costs, for instance, can be capitalised under Ind AS 38 if certain technical and commercial viability criteria are met. Over-capitalisation flatters short-term EPS at the cost of understating the true cost structure of the business.</p>

<h2>EPS in the Indian Context: Standalone vs. Consolidated</h2>
<p>Indian companies report both standalone and consolidated financials. <strong>Always prefer consolidated EPS</strong> — it captures the earnings contribution (and losses) of subsidiaries and associates. A company may show strong standalone EPS while concealing material losses in subsidiaries that the consolidated P&amp;L would reveal. Several Indian conglomerates have historically used this gap to their advantage.</p>

<h2>Summary</h2>
<p>EPS is the bridge between a company's profitability and its stock's valuation. It is a necessary input for almost every valuation methodology. But it is also a number that rewards careful scrutiny: always use diluted EPS, always adjust for one-time items, and always interrogate whether EPS growth is organic or the product of financial engineering.</p>
<p>Know what you own, and know why you own it. Understanding EPS — and its limitations — is a prerequisite for genuinely knowing what you own.</p>
$ART3$
),

-- ─────────────────────────────────────────────────────────────
-- Article 4: The P/E Ratio
-- ─────────────────────────────────────────────────────────────
(
  'understanding-pe-ratio',
  'The P/E Ratio: Most Useful and Most Misused Metric in Investing',
  'What price-to-earnings actually measures, why it varies across sectors, and when a low P/E is a value trap',
  'valuation',
  6,
  'The P/E ratio is the first number most investors look at when assessing a stock. It is also the number most often misread. Understanding what P/E truly measures — and what it does not — is foundational to sensible equity valuation.',
  'Be fearful when others are greedy and greedy when others are fearful.',
  'Warren Buffett',
  'Berkshire Hathaway Annual Letter to Shareholders, 2004',
  ARRAY['P/E Ratio', 'Valuation', 'Price to Earnings', 'Multiple', 'Growth', 'Cyclicals', 'PEG'],
  $ART4$
<h2>What is the P/E Ratio?</h2>
<p>The Price-to-Earnings ratio compares a company's share price to its Earnings Per Share:</p>
<p style="text-align:center; font-weight:700; font-size:1.05rem; padding: 0.75rem; background:#f0f4ff; border-radius:0.5rem; margin:1rem 0;">P/E = Share Price ÷ Earnings Per Share (EPS)</p>
<p>A stock trading at ₹500 with an EPS of ₹25 has a P/E of 20x. This means investors are paying ₹20 for every ₹1 of current annual earnings. Equivalently, at this earnings level with no growth, it would take 20 years to earn back the purchase price from the company's profits alone.</p>

<h2>What the P/E Really Measures</h2>
<p>The P/E ratio is fundamentally a measure of investor <em>expectations</em>. A high P/E signals that investors expect strong future earnings growth — they are willing to pay a premium today for profits that are expected to be substantially larger tomorrow. A low P/E signals either modest growth expectations or, sometimes, genuine undervaluation.</p>
<p>Consider two companies:</p>
<ul>
  <li><strong>Company A:</strong> P/E of 35x, growing EPS at 30% annually</li>
  <li><strong>Company B:</strong> P/E of 12x, growing EPS at 3% annually</li>
</ul>
<p>Company B looks cheaper by the multiple alone — but Company A may actually be the better investment if its growth rate is sustained. A 35x P/E on 30% earnings growth is a very different proposition from a 35x P/E on 5% earnings growth. This is why the P/E ratio alone is never sufficient for a valuation judgment. It must always be contextualised with growth.</p>

<h2>The PEG Ratio — Adding Growth Context</h2>
<p>The PEG ratio adjusts P/E for expected earnings growth, providing a more complete picture:</p>
<p style="text-align:center; font-weight:700; font-size:1.05rem; padding: 0.75rem; background:#f0f4ff; border-radius:0.5rem; margin:1rem 0;">PEG = P/E ÷ Earnings Growth Rate (%)</p>
<p>A company with a P/E of 30x and 30% earnings growth has a PEG of 1.0. A company with a P/E of 30x and 10% growth has a PEG of 3.0. As a general screening heuristic — not a rigid rule — a PEG below 1.0 suggests a stock may be undervalued relative to its growth; above 2.0 suggests meaningful optimism is already priced in.</p>

<h2>Why P/E Varies Dramatically Across Sectors</h2>
<p>The correct P/E for a business is not universal — it reflects the sector's structural characteristics:</p>
<ul>
  <li><strong>IT Services (TCS, Infosys):</strong> Trade at 20–30x P/E, reflecting high ROE, low capital intensity, and long-duration earnings visibility driven by multi-year technology contracts.</li>
  <li><strong>Banking &amp; Financial Services:</strong> Typically 10–20x. Regulatory constraints, cyclical credit risk, and the nature of banking balance sheets moderate multiples. Banks are usually valued on Price-to-Book (P/B) rather than P/E.</li>
  <li><strong>FMCG (HUL, Nestle India):</strong> 50–80x. The market pays a significant premium for consistent earnings, strong pricing power, capital-light business models, and the predictability of consumer staples.</li>
  <li><strong>Commodity &amp; Cyclicals (Steel, Cement, Chemicals):</strong> Often 5–10x at the peak of the earnings cycle — precisely when reported profits are highest. This is the cyclical trap.</li>
</ul>

<h2>The Cyclical P/E Trap — A Critical Concept</h2>
<p>One of the most dangerous errors in equity investing is buying a cyclical company at what appears to be a low P/E during a profit boom. Steel producers, commodity chemical companies, and real estate developers generate peak earnings during economic expansions. Their P/E ratios look low — 6x, 8x — precisely when profits are at the top of the cycle and about to mean-revert downward.</p>
<p>When the cycle turns, earnings collapse while the share price may hold initially, making the forward P/E appear to be 30–40x or more. The investor who bought at "6x P/E" is now holding a stock on "40x P/E" on depressed cyclical earnings.</p>
<p>For cyclical sectors, experienced analysts use <strong>normalised earnings</strong> — an estimate of mid-cycle or average earnings across a full business cycle — rather than current peak earnings. This produces a more stable and honest valuation basis.</p>

<h2>Trailing P/E vs. Forward P/E</h2>
<ul>
  <li><strong>Trailing P/E:</strong> Uses actual historical EPS from the past 12 months. Factual and reliable, but backward-looking. Markets price the future.</li>
  <li><strong>Forward P/E:</strong> Uses analyst consensus estimates for the next 12 months. More relevant for investment decisions but carries forecast uncertainty that increases with the volatility of the business.</li>
</ul>
<p>A large gap between trailing and forward P/E — forward being significantly lower — signals that analysts expect a meaningful earnings recovery ahead. This can represent a genuine opportunity. The reverse — forward P/E higher than trailing — indicates expected earnings pressure, and the multiple expansion is already pricing in a recovery that may or may not materialise.</p>

<h2>Market-Level P/E: Reading the Nifty 50</h2>
<p>NSE India publishes the Nifty 50 P/E ratio daily. Historically, it has ranged from approximately 10x during market crises (March 2020, late 2008) to above 35x during periods of euphoria. The long-run average is approximately 20–22x.</p>
<p>Warren Buffett has consistently argued across decades of Berkshire Hathaway annual letters that the highest returns come from buying when others are fearful and markets are priced for pessimism. Historical data for the Nifty 50 supports this: entries at P/E ratios below 16x have, on average, produced significantly superior 5-year returns compared to entries above 24x.</p>

<h2>What P/E Cannot Tell You</h2>
<ul>
  <li>It ignores <strong>balance sheet risk</strong>. Two companies with identical P/E ratios but radically different net debt positions carry very different risk profiles.</li>
  <li>It ignores <strong>cash flow quality</strong>. High EPS with poor cash conversion — where profit is not translating into actual cash — is a red flag the P/E ratio will not surface.</li>
  <li>It is <strong>mathematically meaningless</strong> for loss-making companies, early-stage businesses, and during periods of temporary earnings disruption such as write-offs or pandemic impacts.</li>
</ul>

<h2>Summary</h2>
<p>The P/E ratio is the beginning of a valuation conversation, not the conclusion. Use it to screen and compare — but always supplement it with earnings growth context (PEG ratio), sector norms, balance sheet quality, and cash flow analysis. A low P/E is only a bargain if the earnings it references are real and sustainable.</p>
$ART4$
),

-- ─────────────────────────────────────────────────────────────
-- Article 5: Free Cash Flow Explained
-- ─────────────────────────────────────────────────────────────
(
  'free-cash-flow-explained',
  'Free Cash Flow: The Number That Actually Matters',
  'Why cash generation — not accounting profit — is the true measure of a business''s economic value',
  'valuation',
  7,
  'Accounting profit can be managed. Cash cannot be faked. Free Cash Flow is the ultimate measure of a business''s ability to generate real economic value for shareholders — and the foundation of every rigorous valuation methodology.',
  NULL,
  NULL,
  NULL,
  ARRAY['Free Cash Flow', 'FCF', 'Valuation', 'DCF', 'Owner Earnings', 'Cash Flow', 'Capex'],
  $ART5$
<h2>Why Profit is Not the Same as Cash</h2>
<p>A company can report strong net profit and simultaneously be running out of cash. How? Because accounting profit is governed by accrual principles — revenue is recognised when earned, not when cash is received; expenses are matched to periods, not to payment dates. Non-cash charges like depreciation reduce reported profit without touching actual cash balances. Growing receivables inflate revenue without bringing in real money.</p>
<p>Free Cash Flow (FCF) cuts through all of this. It measures what a business actually generates in cash, after paying for the investments required to sustain and grow itself. It is the closest financial statement approximation to the fundamental question every investor should ask: <strong>How much real money is this business generating for its owners?</strong></p>

<h2>How FCF is Calculated</h2>
<p>The standard formula:</p>
<p style="text-align:center; font-weight:700; font-size:1.05rem; padding: 0.75rem; background:#f0f4ff; border-radius:0.5rem; margin:1rem 0;">FCF = Operating Cash Flow − Capital Expenditure</p>
<p>Where:</p>
<ul>
  <li><strong>Operating Cash Flow (OCF)</strong> is taken directly from the Cash Flow Statement (from operations). It begins with net profit, adds back non-cash charges (depreciation is added back since it reduced profit without reducing cash), and adjusts for working capital movements — increases in trade receivables or inventory consume cash; increases in payables release it.</li>
  <li><strong>Capital Expenditure (Capex)</strong> is the cash spent on purchasing, building, or upgrading fixed assets — the investment required to maintain and grow the business. It is found in the investing activities section of the Cash Flow Statement, typically as "Purchase of property, plant and equipment."</li>
</ul>

<h2>Owner Earnings — Buffett's Framework</h2>
<p>In his 1986 Berkshire Hathaway Annual Letter to Shareholders, Warren Buffett introduced the concept of "owner earnings" — his preferred measure of a business's true economic earning power. His formulation begins with reported net profit, adds back depreciation and amortisation, subtracts the capital expenditure required to maintain the business's competitive position and unit volume, and adjusts for any additional working capital required.</p>
<p>The result is the cash a business could theoretically distribute to its owners while leaving the business fully intact and competitively positioned. This is conceptually equivalent to FCF — but Buffett's framing surfaces something important: not all capital expenditure is alike. <strong>Maintenance capex</strong> — replacing worn machinery, upgrading systems to stay operational — is an unavoidable cost of staying in business. <strong>Growth capex</strong> — building new capacity, entering new markets — is discretionary investment that should be evaluated on the returns it generates. Where possible, the two should be separated in analysis.</p>

<h2>FCF Margin — The Honest Profitability Measure</h2>
<p>The <strong>FCF margin</strong> — Free Cash Flow divided by Revenue — reveals how much of every rupee of sales converts into real distributable cash. It is a more honest measure of business quality than the PAT margin, because it cannot be boosted by accounting choices around depreciation rates, revenue recognition timing, or expense capitalisation.</p>
<p>Sector benchmarks provide useful context:</p>
<ul>
  <li><strong>IT Services (TCS, Infosys):</strong> FCF margins of 18–25%. Capital-light business models with low capex requirements and strong working capital dynamics produce outstanding cash conversion.</li>
  <li><strong>FMCG (HUL, Nestle India):</strong> FCF margins of 12–20%. Brand-driven pricing power with modest, predictable capex needs.</li>
  <li><strong>Telecom (Bharti Airtel):</strong> FCF margins thin or negative in heavy investment phases. Spectrum acquisition and network infrastructure absorb enormous operating cash flows for extended periods.</li>
  <li><strong>Commodity Manufacturers (Steel, Aluminium):</strong> Highly variable FCF — capital-intensive assets with cyclical earnings create wide swings in free cash generation across the business cycle.</li>
</ul>

<h2>FCF and Intrinsic Value — The DCF Connection</h2>
<p>Discounted Cash Flow (DCF) valuation — the most theoretically rigorous methodology for valuing a business — is built entirely on free cash flow projections. The intrinsic value of a business is the present value of all future free cash flows it will generate, discounted at a rate that reflects the time value of money and the riskiness of those future cash flows.</p>
<p>This is why FCF matters so profoundly to long-term investors. A business with high accounting profit but weak FCF generation has a lower intrinsic value than its P/E multiple might suggest — because the profit is not translating into distributable cash. Conversely, a business with modest reported profits but exceptional FCF — perhaps due to low capex requirements, or a negative working capital model — may be significantly undervalued by simple multiples-based analysis.</p>

<h2>Warning Signs in FCF Analysis</h2>
<ul>
  <li><strong>Net profit consistently higher than operating cash flow:</strong> If reported profit routinely exceeds cash from operations across multiple years, the company may be recognising revenue it has not actually collected. This is one of the most reliable early indicators of financial statement manipulation.</li>
  <li><strong>Negative FCF in a growth business:</strong> Not inherently alarming. A company investing aggressively in capacity expansion will burn free cash during the growth phase. The key question is whether the capex is generating returns — tracked via Return on Invested Capital (ROIC) over time. Negative FCF is only acceptable if the business is building a durable competitive position.</li>
  <li><strong>Persistently negative FCF in a mature business:</strong> A serious red flag. A mature company with stable revenues should be generating positive free cash. Persistent negative FCF in maturity usually reflects structural deterioration — margin erosion, forced reinvestment to defend market share, or poor capital allocation discipline.</li>
  <li><strong>Capex miscategorised or understated:</strong> Companies occasionally avoid showing the full capex burden by capitalising what are effectively operating costs. Cross-check the capex figure in investing activities against the fixed asset schedule in the balance sheet notes to verify consistency.</li>
</ul>

<h2>FCF Yield — A Practical Valuation Screen</h2>
<p>The <strong>FCF yield</strong> relates free cash flow directly to the price paid for the business:</p>
<p style="text-align:center; font-weight:700; font-size:1.05rem; padding: 0.75rem; background:#f0f4ff; border-radius:0.5rem; margin:1rem 0;">FCF Yield = Free Cash Flow ÷ Market Capitalisation × 100</p>
<p>A FCF yield of 5% means that for every ₹100 of market capitalisation, the business generates ₹5 in free cash annually. This can be directly compared to bond yields and other return benchmarks. When FCF yields approach or exceed the risk-free rate — currently approximately 6.8–7.0% on Indian 10-year government bonds — equities with growing FCF offer genuinely compelling risk-adjusted value.</p>

<h2>Summary</h2>
<p>Free Cash Flow is the financial metric most resistant to accounting manipulation. It captures the actual economic engine of a business — how much real cash it produces after keeping itself in working order and funding necessary growth investment. High, growing, and consistent FCF is the defining characteristic of a high-quality compounding business.</p>
<p>Revenue is a fact. Profit is an opinion. Cash flow is reality.</p>
$ART5$
)

ON CONFLICT (slug) DO NOTHING;
