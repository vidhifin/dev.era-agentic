-- ============================================================
-- Promise vs Delivery Tracker — Supabase / PostgreSQL Schema
-- FinRptAnalyser | Version 1.0
-- ============================================================
-- Prerequisites:
--   CREATE EXTENSION IF NOT EXISTS vector;
--   CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
-- ============================================================

-- ── 1. COMPANIES ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pvd_companies (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    symbol          TEXT NOT NULL UNIQUE,          -- e.g. "ITC", "RELIANCE"
    name            TEXT NOT NULL,
    exchange        TEXT NOT NULL DEFAULT 'NSE',   -- NSE | BSE
    sector          TEXT,
    industry        TEXT,
    isin            TEXT UNIQUE,
    market_cap_cr   NUMERIC(18,2),
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pvd_companies_symbol ON pvd_companies(symbol);

-- ── 2. DOCUMENTS ─────────────────────────────────────────────
-- Tracks every ingested document (transcript, report, filing, etc.)
CREATE TABLE IF NOT EXISTS pvd_documents (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_id      UUID NOT NULL REFERENCES pvd_companies(id) ON DELETE CASCADE,
    doc_type        TEXT NOT NULL,   -- earnings_call | press_release | mda | investor_ppt | annual_report | bse_filing | nse_filing
    title           TEXT NOT NULL,
    fiscal_year     TEXT,            -- e.g. "FY26"
    fiscal_quarter  TEXT,            -- e.g. "Q3", "Q4", null for annual
    period_end_date DATE,
    published_date  DATE,
    source_url      TEXT,
    file_path       TEXT,            -- local or storage path
    page_count      INTEGER,
    word_count      INTEGER,
    language        TEXT DEFAULT 'en',
    ingestion_status TEXT DEFAULT 'pending',  -- pending | processing | completed | failed
    ingestion_error  TEXT,
    metadata        JSONB DEFAULT '{}',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pvd_docs_company ON pvd_documents(company_id);
CREATE INDEX idx_pvd_docs_type    ON pvd_documents(doc_type);
CREATE INDEX idx_pvd_docs_period  ON pvd_documents(period_end_date);

-- ── 3. DOCUMENT CHUNKS (RAG) ─────────────────────────────────
-- Each document is split into chunks; each chunk gets an embedding
CREATE TABLE IF NOT EXISTS pvd_document_chunks (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id     UUID NOT NULL REFERENCES pvd_documents(id) ON DELETE CASCADE,
    company_id      UUID NOT NULL REFERENCES pvd_companies(id) ON DELETE CASCADE,
    chunk_index     INTEGER NOT NULL,
    content         TEXT NOT NULL,
    token_count     INTEGER,
    page_number     INTEGER,
    section_title   TEXT,
    section_type    TEXT,   -- forward_looking | guidance | auditor_comment | rpt | unusual_event | general
    embedding       vector(1536),   -- OpenAI text-embedding-3-small dimension
    metadata        JSONB DEFAULT '{}',
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pvd_chunks_doc     ON pvd_document_chunks(document_id);
CREATE INDEX idx_pvd_chunks_company ON pvd_document_chunks(company_id);
CREATE INDEX idx_pvd_chunks_type    ON pvd_document_chunks(section_type);
-- HNSW index for fast ANN search
CREATE INDEX idx_pvd_chunks_embedding ON pvd_document_chunks
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- ── 4. PROMISES / GUIDANCE ───────────────────────────────────
-- Each extracted management promise / forward-looking statement
CREATE TABLE IF NOT EXISTS pvd_promises (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_id      UUID NOT NULL REFERENCES pvd_companies(id) ON DELETE CASCADE,
    document_id     UUID NOT NULL REFERENCES pvd_documents(id) ON DELETE CASCADE,
    chunk_id        UUID REFERENCES pvd_document_chunks(id),

    -- Classification
    category        TEXT NOT NULL,  -- revenue_growth | ebitda_margin | capex | volume | debt_reduction | expansion | product_launch | divestiture | other
    sub_category    TEXT,
    metric_name     TEXT,           -- e.g. "Revenue Growth", "EBITDA Margin", "Hotels Revenue"
    business_unit   TEXT,           -- e.g. "FMCG", "Hotels", "Agri", "ITC Overall"

    -- Verbatim promise
    raw_quote       TEXT NOT NULL,
    speaker_name    TEXT,
    speaker_role    TEXT,           -- CEO | CFO | MD | VP | Analyst | Other

    -- Structured guidance
    guidance_value  NUMERIC(18,4),  -- numeric if quantitative
    guidance_unit   TEXT,           -- % | ₹Cr | x | bps | MT
    guidance_direction TEXT,        -- grow | decline | maintain | achieve | target
    guidance_qualifier TEXT,        -- "at least" | "approximately" | "expect to" | "aim for"
    time_horizon    TEXT,           -- e.g. "FY26" | "next 2 years" | "by Q4 FY27"
    target_quarter  TEXT,           -- Q1/Q2/Q3/Q4
    target_fy       TEXT,           -- FY25/FY26/FY27

    -- Context
    fiscal_year     TEXT NOT NULL,
    fiscal_quarter  TEXT NOT NULL,
    is_quantitative BOOLEAN DEFAULT FALSE,
    confidence_score NUMERIC(4,3),  -- LLM confidence 0-1
    extraction_method TEXT DEFAULT 'llm',  -- llm | rule_based
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pvd_promises_company  ON pvd_promises(company_id);
CREATE INDEX idx_pvd_promises_category ON pvd_promises(category);
CREATE INDEX idx_pvd_promises_fy_q     ON pvd_promises(fiscal_year, fiscal_quarter);
CREATE INDEX idx_pvd_promises_horizon  ON pvd_promises(target_fy, target_quarter);

-- ── 5. ACTUALS / RESULTS ─────────────────────────────────────
-- Actual financial/operational outcomes per period
CREATE TABLE IF NOT EXISTS pvd_actuals (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_id      UUID NOT NULL REFERENCES pvd_companies(id) ON DELETE CASCADE,
    document_id     UUID REFERENCES pvd_documents(id),

    metric_name     TEXT NOT NULL,   -- matches promise metric_name ideally
    business_unit   TEXT,
    fiscal_year     TEXT NOT NULL,
    fiscal_quarter  TEXT NOT NULL,   -- Q1/Q2/Q3/Q4/Full

    actual_value    NUMERIC(18,4),
    actual_unit     TEXT,
    yoy_change_pct  NUMERIC(8,4),
    qoq_change_pct  NUMERIC(8,4),

    source_quote    TEXT,
    source_section  TEXT,

    metadata        JSONB DEFAULT '{}',
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pvd_actuals_company ON pvd_actuals(company_id);
CREATE INDEX idx_pvd_actuals_metric  ON pvd_actuals(metric_name);
CREATE INDEX idx_pvd_actuals_period  ON pvd_actuals(fiscal_year, fiscal_quarter);

-- ── 6. PROMISE–ACTUAL MAPPINGS ───────────────────────────────
-- Links each promise to corresponding actual result + delivery verdict
CREATE TABLE IF NOT EXISTS pvd_promise_actuals (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    promise_id      UUID NOT NULL REFERENCES pvd_promises(id) ON DELETE CASCADE,
    actual_id       UUID REFERENCES pvd_actuals(id),
    company_id      UUID NOT NULL REFERENCES pvd_companies(id) ON DELETE CASCADE,

    -- Delivery verdict
    delivery_status TEXT NOT NULL DEFAULT 'pending',
    -- met | missed | partially_met | exceeded | not_applicable | pending | deferred
    variance_pct    NUMERIC(8,4),    -- (actual - guidance) / guidance * 100
    variance_abs    NUMERIC(18,4),
    delivery_score  NUMERIC(4,3),    -- 0.0 (total miss) to 1.0 (fully met/exceeded)

    -- Management explanation for miss/partial
    management_explanation TEXT,
    explanation_doc_id UUID REFERENCES pvd_documents(id),
    explanation_quarter TEXT,
    explanation_fy TEXT,

    -- Analysis
    llm_analysis    TEXT,            -- LLM-generated comparison narrative
    analyst_notes   TEXT,            -- manual analyst override/notes
    mapped_at       TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pvd_pa_promise ON pvd_promise_actuals(promise_id);
CREATE INDEX idx_pvd_pa_company ON pvd_promise_actuals(company_id);
CREATE INDEX idx_pvd_pa_status  ON pvd_promise_actuals(delivery_status);

-- ── 7. AUDITOR COMMENTS ──────────────────────────────────────
-- Extracted auditor observations, qualifications, EoMs
CREATE TABLE IF NOT EXISTS pvd_auditor_comments (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_id      UUID NOT NULL REFERENCES pvd_companies(id) ON DELETE CASCADE,
    document_id     UUID NOT NULL REFERENCES pvd_documents(id) ON DELETE CASCADE,
    chunk_id        UUID REFERENCES pvd_document_chunks(id),

    comment_type    TEXT NOT NULL,
    -- qualified_opinion | adverse_opinion | disclaimer | emphasis_of_matter |
    -- key_audit_matter | internal_control_weakness | going_concern | other
    severity        TEXT NOT NULL DEFAULT 'medium',   -- low | medium | high | critical
    title           TEXT NOT NULL,
    raw_text        TEXT NOT NULL,
    interpretation  TEXT,           -- LLM-generated plain-English explanation
    red_flag_score  NUMERIC(4,3),   -- 0.0 to 1.0

    fiscal_year     TEXT NOT NULL,
    auditor_name    TEXT,
    auditor_firm    TEXT,
    is_repeat       BOOLEAN DEFAULT FALSE,   -- same issue flagged in prior year?
    prior_year_ref  UUID REFERENCES pvd_auditor_comments(id),

    metadata        JSONB DEFAULT '{}',
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pvd_audit_company ON pvd_auditor_comments(company_id);
CREATE INDEX idx_pvd_audit_type    ON pvd_auditor_comments(comment_type);
CREATE INDEX idx_pvd_audit_sev     ON pvd_auditor_comments(severity);
CREATE INDEX idx_pvd_audit_fy      ON pvd_auditor_comments(fiscal_year);

-- ── 8. RELATED PARTY TRANSACTIONS ────────────────────────────
CREATE TABLE IF NOT EXISTS pvd_related_party_transactions (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_id      UUID NOT NULL REFERENCES pvd_companies(id) ON DELETE CASCADE,
    document_id     UUID NOT NULL REFERENCES pvd_documents(id) ON DELETE CASCADE,
    chunk_id        UUID REFERENCES pvd_document_chunks(id),

    fiscal_year     TEXT NOT NULL,
    fiscal_quarter  TEXT,

    -- Party details
    counterparty_name TEXT NOT NULL,
    counterparty_type TEXT,         -- subsidiary | associate | promoter | director | kmp | other
    relationship      TEXT,

    -- Transaction details
    transaction_type  TEXT NOT NULL, -- sale | purchase | loan | guarantee | lease | service | other
    transaction_description TEXT,
    amount_cr         NUMERIC(18,4),
    currency          TEXT DEFAULT 'INR',
    is_arm_length     BOOLEAN,       -- board certified arm's length?
    approval_status   TEXT,          -- approved | not_disclosed | questioned

    -- Risk assessment
    red_flag_score    NUMERIC(4,3),
    red_flags         TEXT[],        -- array of specific concern tags
    interpretation    TEXT,          -- LLM analysis
    nfra_risk_signal  BOOLEAN DEFAULT FALSE,

    raw_text          TEXT,
    metadata          JSONB DEFAULT '{}',
    created_at        TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pvd_rpt_company  ON pvd_related_party_transactions(company_id);
CREATE INDEX idx_pvd_rpt_fy       ON pvd_related_party_transactions(fiscal_year);
CREATE INDEX idx_pvd_rpt_score    ON pvd_related_party_transactions(red_flag_score);
CREATE INDEX idx_pvd_rpt_type     ON pvd_related_party_transactions(transaction_type);

-- ── 9. UNUSUAL / SUSPICIOUS EVENTS ──────────────────────────
CREATE TABLE IF NOT EXISTS pvd_unusual_events (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_id      UUID NOT NULL REFERENCES pvd_companies(id) ON DELETE CASCADE,
    document_id     UUID REFERENCES pvd_documents(id),
    chunk_id        UUID REFERENCES pvd_document_chunks(id),

    event_type      TEXT NOT NULL,
    -- fund_diversion | evergreening | accounting_change | management_exit |
    -- auditor_change | pledge_increase | promoter_sell | litigation | regulatory_action |
    -- control_override | related_party_anomaly | other
    event_date      DATE,
    fiscal_year     TEXT,
    fiscal_quarter  TEXT,

    title           TEXT NOT NULL,
    description     TEXT NOT NULL,
    raw_text        TEXT,
    severity        TEXT DEFAULT 'medium',   -- low | medium | high | critical
    risk_score      NUMERIC(4,3),

    source_type     TEXT,            -- filing | news | bse_announcement | nse_announcement
    source_ref      TEXT,

    is_verified     BOOLEAN DEFAULT FALSE,
    analyst_note    TEXT,
    metadata        JSONB DEFAULT '{}',
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pvd_events_company  ON pvd_unusual_events(company_id);
CREATE INDEX idx_pvd_events_type     ON pvd_unusual_events(event_type);
CREATE INDEX idx_pvd_events_severity ON pvd_unusual_events(severity);
CREATE INDEX idx_pvd_events_date     ON pvd_unusual_events(event_date);

-- ── 10. CREDIBILITY SCORES (per quarter) ─────────────────────
CREATE TABLE IF NOT EXISTS pvd_credibility_scores (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_id      UUID NOT NULL REFERENCES pvd_companies(id) ON DELETE CASCADE,
    fiscal_year     TEXT NOT NULL,
    fiscal_quarter  TEXT NOT NULL,

    -- Promise delivery metrics
    promises_made   INTEGER DEFAULT 0,
    promises_met    INTEGER DEFAULT 0,
    promises_missed INTEGER DEFAULT 0,
    promises_partial INTEGER DEFAULT 0,
    guidance_hit_rate NUMERIC(5,2),    -- %

    -- Component scores (0-100)
    delivery_score      NUMERIC(5,2),  -- promise vs actual delivery
    auditor_score       NUMERIC(5,2),  -- inverse of audit risk
    rpt_score           NUMERIC(5,2),  -- inverse of RPT risk
    transparency_score  NUMERIC(5,2),  -- quality of disclosures
    consistency_score   NUMERIC(5,2),  -- guidance consistency over time

    -- Composite
    overall_credibility NUMERIC(5,2),  -- weighted composite
    credibility_trend   TEXT,          -- improving | stable | deteriorating
    credibility_grade   TEXT,          -- A+ | A | B+ | B | C | D | F

    -- Flags
    is_over_promiser    BOOLEAN DEFAULT FALSE,
    is_under_promiser   BOOLEAN DEFAULT FALSE,
    repeat_miss_flags   TEXT[],        -- metrics consistently missed

    computed_at     TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(company_id, fiscal_year, fiscal_quarter)
);

CREATE INDEX idx_pvd_cred_company ON pvd_credibility_scores(company_id);
CREATE INDEX idx_pvd_cred_period  ON pvd_credibility_scores(fiscal_year, fiscal_quarter);

-- ── 11. CHAT SESSIONS ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pvd_chat_sessions (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_id  UUID REFERENCES pvd_companies(id),
    user_id     TEXT,               -- auth.uid() or anonymous
    title       TEXT,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    updated_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ── 12. CHAT MESSAGES ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pvd_chat_messages (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    session_id  UUID NOT NULL REFERENCES pvd_chat_sessions(id) ON DELETE CASCADE,
    role        TEXT NOT NULL,      -- user | assistant | system
    content     TEXT NOT NULL,
    sources     JSONB DEFAULT '[]', -- array of {chunk_id, doc_id, doc_title, page, section, snippet}
    model_used  TEXT,
    tokens_used INTEGER,
    latency_ms  INTEGER,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pvd_chat_session ON pvd_chat_messages(session_id);

-- ── 13. INGESTION JOBS ───────────────────────────────────────
CREATE TABLE IF NOT EXISTS pvd_ingestion_jobs (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_id  UUID REFERENCES pvd_companies(id),
    document_id UUID REFERENCES pvd_documents(id),
    job_type    TEXT NOT NULL,  -- full_ingest | re_embed | extract_promises | analyze_auditor | score_credibility
    status      TEXT DEFAULT 'queued',  -- queued | running | completed | failed
    started_at  TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    error_msg   TEXT,
    progress    JSONB DEFAULT '{}',
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ── VECTOR SIMILARITY SEARCH FUNCTION ────────────────────────
CREATE OR REPLACE FUNCTION pvd_match_chunks(
    query_embedding  vector(1536),
    match_threshold  FLOAT    DEFAULT 0.70,
    match_count      INT      DEFAULT 10,
    filter_company   UUID     DEFAULT NULL,
    filter_doc_type  TEXT[]   DEFAULT NULL,
    filter_section   TEXT[]   DEFAULT NULL
)
RETURNS TABLE (
    id              UUID,
    document_id     UUID,
    company_id      UUID,
    content         TEXT,
    section_type    TEXT,
    section_title   TEXT,
    page_number     INTEGER,
    similarity      FLOAT,
    metadata        JSONB
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT
        c.id,
        c.document_id,
        c.company_id,
        c.content,
        c.section_type,
        c.section_title,
        c.page_number,
        1 - (c.embedding <=> query_embedding) AS similarity,
        c.metadata
    FROM pvd_document_chunks c
    JOIN pvd_documents d ON d.id = c.document_id
    WHERE
        1 - (c.embedding <=> query_embedding) > match_threshold
        AND (filter_company IS NULL OR c.company_id = filter_company)
        AND (filter_doc_type IS NULL OR d.doc_type = ANY(filter_doc_type))
        AND (filter_section IS NULL OR c.section_type = ANY(filter_section))
    ORDER BY c.embedding <=> query_embedding
    LIMIT match_count;
END;
$$;

-- ── GUIDANCE HIT RATE FUNCTION ───────────────────────────────
CREATE OR REPLACE FUNCTION pvd_guidance_hit_rate(
    p_company_id UUID,
    p_quarters   INT DEFAULT 4
)
RETURNS TABLE (
    total_promises  BIGINT,
    met             BIGINT,
    missed          BIGINT,
    partial         BIGINT,
    hit_rate_pct    NUMERIC
)
LANGUAGE sql
AS $$
    WITH ranked AS (
        SELECT pa.*,
               ROW_NUMBER() OVER (
                   PARTITION BY pa.company_id
                   ORDER BY pr.fiscal_year DESC, pr.fiscal_quarter DESC
               ) AS rn
        FROM pvd_promise_actuals pa
        JOIN pvd_promises pr ON pr.id = pa.promise_id
        WHERE pa.company_id = p_company_id
          AND pa.delivery_status != 'pending'
    )
    SELECT
        COUNT(*)                                                    AS total_promises,
        COUNT(*) FILTER (WHERE delivery_status IN ('met','exceeded')) AS met,
        COUNT(*) FILTER (WHERE delivery_status = 'missed')          AS missed,
        COUNT(*) FILTER (WHERE delivery_status = 'partially_met')   AS partial,
        ROUND(
            100.0 * COUNT(*) FILTER (WHERE delivery_status IN ('met','exceeded','partially_met'))
            / NULLIF(COUNT(*), 0),
            2
        )                                                           AS hit_rate_pct
    FROM ranked
    WHERE rn <= p_quarters;
$$;

-- ── RLS POLICIES (enable per environment) ───────────────────
-- ALTER TABLE pvd_companies ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE pvd_documents ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE pvd_document_chunks ENABLE ROW LEVEL SECURITY;
-- ... (add policies based on your auth setup)

-- ── UPDATED_AT TRIGGER ───────────────────────────────────────
CREATE OR REPLACE FUNCTION pvd_set_updated_at()
RETURNS TRIGGER AS $$
BEGIN NEW.updated_at = NOW(); RETURN NEW; END;
$$ LANGUAGE plpgsql;

DO $$ DECLARE t TEXT;
BEGIN
  FOR t IN VALUES ('pvd_companies'),('pvd_documents'),('pvd_promises'),('pvd_promise_actuals')
  LOOP
    EXECUTE format(
      'CREATE TRIGGER trg_%s_updated_at
       BEFORE UPDATE ON %s
       FOR EACH ROW EXECUTE FUNCTION pvd_set_updated_at();', t, t
    );
  END LOOP;
END $$;
