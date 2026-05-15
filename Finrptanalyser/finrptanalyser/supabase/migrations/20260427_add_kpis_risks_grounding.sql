-- ============================================================
-- Migration: KPI table, Risk table, grounding columns
-- Run this in: Supabase Dashboard → SQL Editor → Run
-- ============================================================

-- ── 1. Financial KPIs ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pvd_kpis (
  id              UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  company_id      UUID NOT NULL REFERENCES pvd_companies(id) ON DELETE CASCADE,
  document_id     UUID NOT NULL REFERENCES pvd_documents(id) ON DELETE CASCADE,

  -- What was extracted
  metric_name     TEXT NOT NULL,                         -- e.g. "Revenue", "EBITDA Margin"
  business_unit   TEXT NOT NULL DEFAULT 'Consolidated',  -- segment or "Consolidated"
  period          TEXT NOT NULL,                         -- e.g. "Q3 FY26"
  period_type     TEXT NOT NULL DEFAULT 'quarterly',     -- quarterly | half_yearly | annual | ytd
  value           NUMERIC,
  unit            TEXT,                                  -- "₹ Cr", "%", "x", etc.
  yoy_change_pct  NUMERIC,
  qoq_change_pct  NUMERIC,
  raw_quote       TEXT NOT NULL DEFAULT '',              -- verbatim sentence from document
  is_actual       BOOLEAN NOT NULL DEFAULT TRUE,         -- false = guidance/target

  -- Fiscal period
  fiscal_year     TEXT NOT NULL,
  fiscal_quarter  TEXT NOT NULL DEFAULT '',

  -- Source grounding (LangExtract-style)
  is_grounded     BOOLEAN NOT NULL DEFAULT FALSE,        -- was raw_quote found in source?
  char_start      INTEGER,                               -- character offset in source text
  char_end        INTEGER,
  match_quality   TEXT NOT NULL DEFAULT 'none',          -- exact | partial | none

  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS pvd_kpis_company_idx   ON pvd_kpis(company_id);
CREATE INDEX IF NOT EXISTS pvd_kpis_document_idx  ON pvd_kpis(document_id);
CREATE INDEX IF NOT EXISTS pvd_kpis_metric_idx    ON pvd_kpis(metric_name);
CREATE INDEX IF NOT EXISTS pvd_kpis_period_idx    ON pvd_kpis(fiscal_year, fiscal_quarter);
CREATE INDEX IF NOT EXISTS pvd_kpis_grounded_idx  ON pvd_kpis(is_grounded);

-- Enable RLS (match existing pvd_* table policy pattern)
ALTER TABLE pvd_kpis ENABLE ROW LEVEL SECURITY;
CREATE POLICY "Service role full access on pvd_kpis"
  ON pvd_kpis FOR ALL
  USING (TRUE)
  WITH CHECK (TRUE);

-- ── 2. Key Risks ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pvd_risks (
  id                   UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  company_id           UUID NOT NULL REFERENCES pvd_companies(id) ON DELETE CASCADE,
  document_id          UUID NOT NULL REFERENCES pvd_documents(id) ON DELETE CASCADE,

  -- Extracted risk
  risk_category        TEXT NOT NULL DEFAULT 'other',
    -- market | operational | regulatory | competitive | financial | esg | geopolitical | other
  severity             TEXT NOT NULL DEFAULT 'medium',
    -- low | medium | high | critical
  title                TEXT NOT NULL,
  description          TEXT NOT NULL DEFAULT '',
  raw_quote            TEXT NOT NULL DEFAULT '',
  affected_segment     TEXT,
  is_new_risk          BOOLEAN NOT NULL DEFAULT FALSE,
  mitigation_mentioned BOOLEAN NOT NULL DEFAULT FALSE,

  -- Fiscal period
  fiscal_year          TEXT NOT NULL,
  fiscal_quarter       TEXT NOT NULL DEFAULT '',

  -- Source grounding
  is_grounded          BOOLEAN NOT NULL DEFAULT FALSE,
  char_start           INTEGER,
  char_end             INTEGER,
  match_quality        TEXT NOT NULL DEFAULT 'none',

  created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS pvd_risks_company_idx   ON pvd_risks(company_id);
CREATE INDEX IF NOT EXISTS pvd_risks_document_idx  ON pvd_risks(document_id);
CREATE INDEX IF NOT EXISTS pvd_risks_category_idx  ON pvd_risks(risk_category);
CREATE INDEX IF NOT EXISTS pvd_risks_severity_idx  ON pvd_risks(severity);
CREATE INDEX IF NOT EXISTS pvd_risks_grounded_idx  ON pvd_risks(is_grounded);

ALTER TABLE pvd_risks ENABLE ROW LEVEL SECURITY;
CREATE POLICY "Service role full access on pvd_risks"
  ON pvd_risks FOR ALL
  USING (TRUE)
  WITH CHECK (TRUE);

-- ── 3. Add grounding columns to existing extraction tables ────
-- promise-extractor and auditor-analyzer now also verify quotes

ALTER TABLE pvd_promises
  ADD COLUMN IF NOT EXISTS is_grounded   BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS char_start    INTEGER,
  ADD COLUMN IF NOT EXISTS char_end      INTEGER,
  ADD COLUMN IF NOT EXISTS match_quality TEXT NOT NULL DEFAULT 'none';

ALTER TABLE pvd_auditor_comments
  ADD COLUMN IF NOT EXISTS is_grounded   BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS char_start    INTEGER,
  ADD COLUMN IF NOT EXISTS char_end      INTEGER,
  ADD COLUMN IF NOT EXISTS match_quality TEXT NOT NULL DEFAULT 'none';

-- pvd_related_party_transactions grounding columns (uncomment if that table exists in your schema)
-- ALTER TABLE pvd_related_party_transactions
--   ADD COLUMN IF NOT EXISTS is_grounded   BOOLEAN NOT NULL DEFAULT FALSE,
--   ADD COLUMN IF NOT EXISTS char_start    INTEGER,
--   ADD COLUMN IF NOT EXISTS char_end      INTEGER,
--   ADD COLUMN IF NOT EXISTS match_quality TEXT NOT NULL DEFAULT 'none';
