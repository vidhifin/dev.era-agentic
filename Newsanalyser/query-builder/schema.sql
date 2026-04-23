-- ============================================================
-- Query Builder Module — PostgreSQL Schema
-- BharatWealth Stock News Impact Analysis Dashboard
-- ============================================================

-- Enable extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";  -- For fuzzy text search on company names

-- ============================================================
-- COMPANIES & SECTOR MASTER
-- ============================================================

CREATE TABLE sectors (
    id          SERIAL PRIMARY KEY,
    name        VARCHAR(100) NOT NULL UNIQUE,   -- e.g. "Banking", "IT", "FMCG"
    category    VARCHAR(50),                    -- e.g. "Financial", "Technology"
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE companies (
    id              SERIAL PRIMARY KEY,
    ticker          VARCHAR(20) NOT NULL UNIQUE,   -- NSE ticker e.g. "HDFCBANK"
    bse_code        VARCHAR(10),                   -- BSE scrip code e.g. "500180"
    name            VARCHAR(200) NOT NULL,          -- Full company name
    short_name      VARCHAR(100),                  -- Display name e.g. "HDFC Bank"
    sector_id       INTEGER REFERENCES sectors(id),
    industry        VARCHAR(100),
    exchange        VARCHAR(10) DEFAULT 'NSE',     -- NSE / BSE / BOTH
    isin            VARCHAR(12) UNIQUE,
    market_cap_cr   NUMERIC(18,2),                 -- Latest market cap in crores
    is_active       BOOLEAN DEFAULT TRUE,
    nifty50         BOOLEAN DEFAULT FALSE,
    nifty500        BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_companies_ticker  ON companies(ticker);
CREATE INDEX idx_companies_name    ON companies USING gin(name gin_trgm_ops);
CREATE INDEX idx_companies_sector  ON companies(sector_id);

-- ============================================================
-- ANNUAL FINANCIALS (P&L, Balance Sheet, Cash Flow)
-- ============================================================

CREATE TABLE financials_annual (
    id              BIGSERIAL PRIMARY KEY,
    company_id      INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    fiscal_year     SMALLINT NOT NULL,          -- e.g. 2024 means FY2023-24 ending Mar 2024
    period_end      DATE NOT NULL,              -- Actual period end date (March 31 or Sep 30 for banks)

    -- P&L (in Crores)
    revenue         NUMERIC(18,2),             -- Net Sales / Revenue from Operations
    other_income    NUMERIC(18,2),
    total_income    NUMERIC(18,2),
    ebitda          NUMERIC(18,2),
    depreciation    NUMERIC(18,2),
    ebit            NUMERIC(18,2),
    interest        NUMERIC(18,2),
    pbt             NUMERIC(18,2),             -- Profit Before Tax
    tax             NUMERIC(18,2),
    pat             NUMERIC(18,2),             -- Profit After Tax (Net Profit)
    minority_int    NUMERIC(18,2),
    pat_consol      NUMERIC(18,2),             -- Consolidated PAT
    dividend        NUMERIC(18,2),             -- Total dividend paid

    -- Balance Sheet (in Crores)
    equity_capital  NUMERIC(18,2),
    reserves        NUMERIC(18,2),
    net_worth       NUMERIC(18,2),             -- Equity + Reserves
    total_debt      NUMERIC(18,2),
    long_term_debt  NUMERIC(18,2),
    short_term_debt NUMERIC(18,2),
    total_assets    NUMERIC(18,2),
    fixed_assets    NUMERIC(18,2),
    cwip            NUMERIC(18,2),             -- Capital Work in Progress
    investments     NUMERIC(18,2),
    current_assets  NUMERIC(18,2),
    current_liab    NUMERIC(18,2),
    cash            NUMERIC(18,2),
    receivables     NUMERIC(18,2),
    inventory       NUMERIC(18,2),

    -- Cash Flow (in Crores)
    cfo             NUMERIC(18,2),             -- Operating Cash Flow
    capex           NUMERIC(18,2),             -- Capital Expenditure (absolute value)
    fcf             NUMERIC(18,2),             -- Free Cash Flow = CFO - Capex
    cfi             NUMERIC(18,2),             -- Investing Cash Flow
    cff             NUMERIC(18,2),             -- Financing Cash Flow

    -- Per Share Data (Rs.)
    eps             NUMERIC(10,4),             -- Basic EPS
    eps_diluted     NUMERIC(10,4),
    bvps            NUMERIC(10,4),             -- Book Value Per Share
    dps             NUMERIC(10,4),             -- Dividend Per Share
    face_value      NUMERIC(10,2),

    -- Shares
    shares_out      NUMERIC(18,4),             -- Shares outstanding (crores)

    -- Data Quality
    is_consolidated BOOLEAN DEFAULT TRUE,
    data_source     VARCHAR(50),               -- e.g. 'screener', 'bse', 'manual'
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW(),

    UNIQUE(company_id, fiscal_year, is_consolidated)
);

CREATE INDEX idx_fin_annual_company ON financials_annual(company_id);
CREATE INDEX idx_fin_annual_year    ON financials_annual(fiscal_year);

-- ============================================================
-- QUARTERLY FINANCIALS
-- ============================================================

CREATE TABLE financials_quarterly (
    id              BIGSERIAL PRIMARY KEY,
    company_id      INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    quarter         VARCHAR(10) NOT NULL,       -- e.g. "Q3FY25"
    period_start    DATE NOT NULL,
    period_end      DATE NOT NULL,

    -- P&L (in Crores)
    revenue         NUMERIC(18,2),
    ebitda          NUMERIC(18,2),
    pat             NUMERIC(18,2),
    eps             NUMERIC(10,4),

    -- YoY Growth (computed, stored for fast querying)
    revenue_yoy     NUMERIC(8,4),              -- Revenue YoY % (0.15 = 15%)
    pat_yoy         NUMERIC(8,4),
    ebitda_yoy      NUMERIC(8,4),

    -- Margins (computed, stored for fast querying)
    opm             NUMERIC(8,4),              -- Operating Margin
    npm             NUMERIC(8,4),              -- Net Margin

    is_consolidated BOOLEAN DEFAULT TRUE,
    data_source     VARCHAR(50),
    created_at      TIMESTAMPTZ DEFAULT NOW(),

    UNIQUE(company_id, quarter, is_consolidated)
);

CREATE INDEX idx_fin_qtr_company ON financials_quarterly(company_id);
CREATE INDEX idx_fin_qtr_quarter ON financials_quarterly(quarter);

-- ============================================================
-- COMPUTED RATIOS (pre-calculated for query performance)
-- ============================================================

CREATE TABLE financial_ratios (
    id                  BIGSERIAL PRIMARY KEY,
    company_id          INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    fiscal_year         SMALLINT NOT NULL,
    as_of_date          DATE,                  -- Date these ratios were computed

    -- Profitability Ratios
    opm                 NUMERIC(8,4),          -- Operating Profit Margin (EBITDA/Revenue)
    npm                 NUMERIC(8,4),          -- Net Profit Margin (PAT/Revenue)
    roe                 NUMERIC(8,4),          -- Return on Equity = PAT / Avg Net Worth
    roce                NUMERIC(8,4),          -- Return on Capital Employed
    roa                 NUMERIC(8,4),          -- Return on Assets
    roic                NUMERIC(8,4),          -- Return on Invested Capital

    -- Leverage Ratios
    de_ratio            NUMERIC(8,4),          -- Debt to Equity
    debt_to_ebitda      NUMERIC(8,4),
    interest_coverage   NUMERIC(8,4),          -- EBIT / Interest
    current_ratio       NUMERIC(8,4),
    quick_ratio         NUMERIC(8,4),

    -- Efficiency Ratios
    asset_turnover      NUMERIC(8,4),
    inventory_days      NUMERIC(8,2),
    receivable_days     NUMERIC(8,2),
    payable_days        NUMERIC(8,2),
    cash_conversion     NUMERIC(8,2),          -- CCC = Inv Days + Rec Days - Pay Days

    -- Growth Rates (CAGR, stored as decimals e.g. 0.15 = 15%)
    rev_cagr_3y         NUMERIC(8,4),
    rev_cagr_5y         NUMERIC(8,4),
    rev_cagr_7y         NUMERIC(8,4),
    rev_cagr_10y        NUMERIC(8,4),
    pat_cagr_3y         NUMERIC(8,4),
    pat_cagr_5y         NUMERIC(8,4),
    pat_cagr_7y         NUMERIC(8,4),
    pat_cagr_10y        NUMERIC(8,4),
    eps_cagr_3y         NUMERIC(8,4),
    eps_cagr_5y         NUMERIC(8,4),

    -- Historical Averages
    avg_roe_3y          NUMERIC(8,4),
    avg_roe_5y          NUMERIC(8,4),
    avg_roce_3y         NUMERIC(8,4),
    avg_roce_5y         NUMERIC(8,4),
    avg_opm_3y          NUMERIC(8,4),
    avg_opm_5y          NUMERIC(8,4),

    -- Min / Max (trailing 5 years)
    min_roe_5y          NUMERIC(8,4),
    max_roe_5y          NUMERIC(8,4),
    min_opm_5y          NUMERIC(8,4),
    max_opm_5y          NUMERIC(8,4),

    -- Per Share derived
    graham_number       NUMERIC(10,4),         -- sqrt(22.5 × EPS × BVPS)
    ttm_eps             NUMERIC(10,4),
    ttm_revenue_cr      NUMERIC(18,2),
    ttm_pat_cr          NUMERIC(18,2),

    -- Dividend
    dividend_yield      NUMERIC(8,4),          -- DPS / CMP
    payout_ratio        NUMERIC(8,4),          -- DPS / EPS

    -- FCF
    fcf_yield           NUMERIC(8,4),          -- FCF / Market Cap
    fcf_margin          NUMERIC(8,4),          -- FCF / Revenue

    -- Consistency flags
    profit_consistent_5y    BOOLEAN,           -- Profit positive for all 5 years
    revenue_consistent_5y   BOOLEAN,
    roce_gt20_5y            BOOLEAN,           -- ROCE > 20% for all 5 years
    zero_debt               BOOLEAN,

    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW(),

    UNIQUE(company_id, fiscal_year)
);

CREATE INDEX idx_ratios_company ON financial_ratios(company_id);
CREATE INDEX idx_ratios_year    ON financial_ratios(fiscal_year);
-- Partial indexes for common filter patterns
CREATE INDEX idx_ratios_roce    ON financial_ratios(roce) WHERE roce IS NOT NULL;
CREATE INDEX idx_ratios_roe     ON financial_ratios(roe)  WHERE roe  IS NOT NULL;
CREATE INDEX idx_ratios_de      ON financial_ratios(de_ratio) WHERE de_ratio IS NOT NULL;

-- ============================================================
-- LIVE MARKET DATA (updated intraday)
-- ============================================================

CREATE TABLE market_data (
    id              BIGSERIAL PRIMARY KEY,
    company_id      INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    as_of           TIMESTAMPTZ NOT NULL,

    -- Price
    cmp             NUMERIC(12,2) NOT NULL,    -- Current Market Price
    open            NUMERIC(12,2),
    high_52w        NUMERIC(12,2),
    low_52w         NUMERIC(12,2),
    prev_close      NUMERIC(12,2),
    day_change_pct  NUMERIC(8,4),

    -- Market Cap (in Crores)
    market_cap_cr   NUMERIC(18,2),

    -- Valuation Multiples (computed from CMP + latest financials)
    pe              NUMERIC(10,4),             -- P/E (TTM)
    pb              NUMERIC(10,4),             -- P/B
    ps              NUMERIC(10,4),             -- P/Sales
    ev_ebitda       NUMERIC(10,4),
    ev_sales        NUMERIC(10,4),
    peg             NUMERIC(10,4),             -- PEG = PE / EPS Growth Rate

    -- Volume
    volume          BIGINT,
    avg_volume_30d  BIGINT,

    UNIQUE(company_id, as_of)
);

CREATE INDEX idx_market_company ON market_data(company_id);
CREATE INDEX idx_market_asof    ON market_data(as_of DESC);

-- View: latest market data per company
CREATE VIEW market_data_latest AS
SELECT DISTINCT ON (company_id) *
FROM   market_data
ORDER  BY company_id, as_of DESC;

-- ============================================================
-- SAVED QUERIES (user-created query library)
-- ============================================================

CREATE TABLE query_templates (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id         VARCHAR(100),              -- From auth system; NULL = public/system
    name            VARCHAR(200) NOT NULL,
    description     TEXT,
    nl_query        TEXT NOT NULL,             -- Original natural language query
    structured      JSONB NOT NULL,            -- Parsed query as JSON (filters, sorts, etc.)
    sql_query       TEXT,                      -- Generated SQL (cached)
    category        VARCHAR(50),              -- 'value', 'growth', 'dividend', 'quality', 'custom'
    tags            TEXT[],
    is_public       BOOLEAN DEFAULT FALSE,
    run_count       INTEGER DEFAULT 0,
    last_run_at     TIMESTAMPTZ,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_qtpl_user     ON query_templates(user_id);
CREATE INDEX idx_qtpl_public   ON query_templates(is_public) WHERE is_public = TRUE;
CREATE INDEX idx_qtpl_category ON query_templates(category);

-- ============================================================
-- QUERY EXECUTION LOG (analytics + debugging)
-- ============================================================

CREATE TABLE query_logs (
    id              BIGSERIAL PRIMARY KEY,
    user_id         VARCHAR(100),
    session_id      VARCHAR(100),
    nl_query        TEXT NOT NULL,
    structured      JSONB,
    sql_generated   TEXT,
    result_count    INTEGER,
    exec_ms         INTEGER,                   -- Query execution time in ms
    llm_used        BOOLEAN DEFAULT FALSE,
    llm_model       VARCHAR(50),
    error           TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_qlogs_created ON query_logs(created_at DESC);

-- ============================================================
-- UTILITY: MASTER FLAT VIEW
-- (Joins companies + latest ratios + market data for fast querying)
-- ============================================================

CREATE MATERIALIZED VIEW mv_stock_screener AS
SELECT
    c.ticker,
    c.name,
    c.short_name,
    s.name                  AS sector,
    c.industry,
    c.nifty50,
    c.nifty500,

    -- Market
    md.cmp,
    md.market_cap_cr,
    md.pe,
    md.pb,
    md.ps,
    md.ev_ebitda,
    md.peg,
    md.high_52w,
    md.low_52w,
    md.day_change_pct,

    -- TTM P&L
    r.ttm_revenue_cr,
    r.ttm_pat_cr,
    r.ttm_eps,

    -- Margins
    r.opm,
    r.npm,

    -- Returns
    r.roe,
    r.roce,
    r.roa,
    r.roic,

    -- Leverage
    r.de_ratio,
    r.debt_to_ebitda,
    r.interest_coverage,
    r.current_ratio,

    -- Growth (3Y CAGR)
    r.rev_cagr_3y,
    r.rev_cagr_5y,
    r.pat_cagr_3y,
    r.pat_cagr_5y,
    r.eps_cagr_3y,
    r.eps_cagr_5y,

    -- Averages
    r.avg_roe_5y,
    r.avg_roce_5y,
    r.avg_opm_5y,

    -- Dividend
    r.dividend_yield,
    r.payout_ratio,

    -- FCF
    r.fcf_yield,
    r.fcf_margin,

    -- Per share
    r.graham_number,

    -- Consistency
    r.profit_consistent_5y,
    r.roce_gt20_5y,
    r.zero_debt,

    -- CAGR variants
    r.rev_cagr_7y,
    r.rev_cagr_10y,
    r.pat_cagr_7y,
    r.pat_cagr_10y,

    md.as_of            AS market_data_updated,
    r.updated_at        AS ratios_updated

FROM       companies       c
LEFT JOIN  sectors         s  ON s.id  = c.sector_id
LEFT JOIN  financial_ratios r ON r.company_id = c.id
                              AND r.fiscal_year = (
                                  SELECT MAX(fiscal_year)
                                  FROM   financial_ratios r2
                                  WHERE  r2.company_id = c.id
                              )
LEFT JOIN  market_data_latest md ON md.company_id = c.id
WHERE  c.is_active = TRUE
WITH DATA;

CREATE UNIQUE INDEX idx_mv_screener_ticker ON mv_stock_screener(ticker);
CREATE INDEX idx_mv_screener_roce    ON mv_stock_screener(roce);
CREATE INDEX idx_mv_screener_roe     ON mv_stock_screener(roe);
CREATE INDEX idx_mv_screener_pe      ON mv_stock_screener(pe);
CREATE INDEX idx_mv_screener_mcap    ON mv_stock_screener(market_cap_cr);
CREATE INDEX idx_mv_screener_sector  ON mv_stock_screener(sector);

-- Refresh command (run via cron or after market data update):
-- REFRESH MATERIALIZED VIEW CONCURRENTLY mv_stock_screener;

-- ============================================================
-- HELPER FUNCTIONS
-- ============================================================

-- CAGR calculator (used by data pipeline, not query time)
CREATE OR REPLACE FUNCTION cagr(start_val NUMERIC, end_val NUMERIC, years INTEGER)
RETURNS NUMERIC AS $$
BEGIN
    IF start_val IS NULL OR end_val IS NULL OR years IS NULL OR years = 0 THEN
        RETURN NULL;
    END IF;
    IF start_val <= 0 THEN RETURN NULL; END IF;
    RETURN POWER(end_val / start_val, 1.0 / years) - 1;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- Graham Number
CREATE OR REPLACE FUNCTION graham_number(eps NUMERIC, bvps NUMERIC)
RETURNS NUMERIC AS $$
BEGIN
    IF eps IS NULL OR bvps IS NULL OR eps <= 0 OR bvps <= 0 THEN
        RETURN NULL;
    END IF;
    RETURN ROUND(SQRT(22.5 * eps * bvps), 2);
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- ============================================================
-- SEED: Default system query templates
-- ============================================================

INSERT INTO query_templates (name, description, nl_query, structured, category, is_public, tags) VALUES
(
    'Consistent Compounders',
    'High-quality businesses with consistent growth and returns',
    'ROCE above 20% for last 5 years and revenue CAGR above 15% for 5 years and profit consistent every year and debt to equity below 0.5',
    '{"filters":[{"metric":"roce","op":"gt","value":0.20,"period":"5y_all"},{"metric":"rev_cagr_5y","op":"gt","value":0.15},{"metric":"profit_consistent_5y","op":"eq","value":true},{"metric":"de_ratio","op":"lt","value":0.5}],"sort":{"metric":"roce","dir":"desc"}}',
    'quality', TRUE, ARRAY['compounders', 'quality', 'growth']
),
(
    'Graham Value Picks',
    'Stocks trading below Graham Number with low debt',
    'Price below Graham Number and debt to equity below 1 and market cap above 500 crore',
    '{"filters":[{"metric":"cmp_vs_graham","op":"lt","value":1.0},{"metric":"de_ratio","op":"lt","value":1.0},{"metric":"market_cap_cr","op":"gt","value":500}],"sort":{"metric":"market_cap_cr","dir":"desc"}}',
    'value', TRUE, ARRAY['graham', 'value', 'deep-value']
),
(
    'High Dividend Payers',
    'Reliable dividend stocks with sustainable payout',
    'Dividend yield above 3% and payout ratio below 60% and profit consistent for 5 years',
    '{"filters":[{"metric":"dividend_yield","op":"gt","value":0.03},{"metric":"payout_ratio","op":"lt","value":0.60},{"metric":"profit_consistent_5y","op":"eq","value":true}],"sort":{"metric":"dividend_yield","dir":"desc"}}',
    'dividend', TRUE, ARRAY['dividend', 'income', 'yield']
),
(
    'Debt-Free Growth',
    'Zero or near-zero debt with strong growth',
    'Debt to equity below 0.1 and revenue CAGR above 20% for 3 years and ROE above 15%',
    '{"filters":[{"metric":"de_ratio","op":"lt","value":0.1},{"metric":"rev_cagr_3y","op":"gt","value":0.20},{"metric":"roe","op":"gt","value":0.15}],"sort":{"metric":"rev_cagr_3y","dir":"desc"}}',
    'growth', TRUE, ARRAY['debt-free', 'growth']
),
(
    'Beaten Down Quality',
    'Quality stocks near 52-week lows',
    'ROCE above 15% and net profit margin above 10% and price within 20% of 52-week low',
    '{"filters":[{"metric":"roce","op":"gt","value":0.15},{"metric":"npm","op":"gt","value":0.10},{"metric":"pct_from_52w_low","op":"lt","value":0.20}],"sort":{"metric":"roce","dir":"desc"}}',
    'value', TRUE, ARRAY['contrarian', 'quality', 'beaten-down']
);
