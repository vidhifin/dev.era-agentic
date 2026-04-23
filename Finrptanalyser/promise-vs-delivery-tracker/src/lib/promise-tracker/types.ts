// ============================================================
// Promise vs Delivery Tracker — TypeScript Types
// FinRptAnalyser
// ============================================================

export type Exchange = 'NSE' | 'BSE';
export type DocumentType =
  | 'earnings_call'
  | 'press_release'
  | 'mda'
  | 'investor_ppt'
  | 'annual_report'
  | 'bse_filing'
  | 'nse_filing'
  | 'other';

export type IngestionStatus = 'pending' | 'processing' | 'completed' | 'failed';
export type SectionType =
  | 'forward_looking'
  | 'guidance'
  | 'auditor_comment'
  | 'rpt'
  | 'unusual_event'
  | 'general';

export type DeliveryStatus =
  | 'met'
  | 'missed'
  | 'partially_met'
  | 'exceeded'
  | 'not_applicable'
  | 'pending'
  | 'deferred';

export type Severity = 'low' | 'medium' | 'high' | 'critical';
export type CredibilityTrend = 'improving' | 'stable' | 'deteriorating';
export type CredibilityGrade = 'A+' | 'A' | 'B+' | 'B' | 'C' | 'D' | 'F';

// ── Company ───────────────────────────────────────────────────
export interface Company {
  id: string;
  symbol: string;
  name: string;
  exchange: Exchange;
  sector?: string;
  industry?: string;
  isin?: string;
  market_cap_cr?: number;
  created_at: string;
  updated_at: string;
}

// ── Document ──────────────────────────────────────────────────
export interface PvdDocument {
  id: string;
  company_id: string;
  doc_type: DocumentType;
  title: string;
  fiscal_year?: string;
  fiscal_quarter?: string;
  period_end_date?: string;
  published_date?: string;
  source_url?: string;
  file_path?: string;
  page_count?: number;
  word_count?: number;
  language: string;
  ingestion_status: IngestionStatus;
  ingestion_error?: string;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  // Joined
  company?: Company;
}

// ── Document Chunk ────────────────────────────────────────────
export interface DocumentChunk {
  id: string;
  document_id: string;
  company_id: string;
  chunk_index: number;
  content: string;
  token_count?: number;
  page_number?: number;
  section_title?: string;
  section_type?: SectionType;
  embedding?: number[];
  metadata: Record<string, unknown>;
  created_at: string;
  // Joined
  document?: PvdDocument;
}

export interface MatchedChunk {
  id: string;
  document_id: string;
  company_id: string;
  content: string;
  section_type?: string;
  section_title?: string;
  page_number?: number;
  similarity: number;
  metadata: Record<string, unknown>;
  // Joined
  document?: PvdDocument;
}

// ── Promise / Guidance ────────────────────────────────────────
export type PromiseCategory =
  | 'revenue_growth'
  | 'ebitda_margin'
  | 'capex'
  | 'volume'
  | 'debt_reduction'
  | 'expansion'
  | 'product_launch'
  | 'divestiture'
  | 'dividend'
  | 'other';

export interface ManagementPromise {
  id: string;
  company_id: string;
  document_id: string;
  chunk_id?: string;
  category: PromiseCategory;
  sub_category?: string;
  metric_name?: string;
  business_unit?: string;
  raw_quote: string;
  speaker_name?: string;
  speaker_role?: string;
  guidance_value?: number;
  guidance_unit?: string;
  guidance_direction?: string;
  guidance_qualifier?: string;
  time_horizon?: string;
  target_quarter?: string;
  target_fy?: string;
  fiscal_year: string;
  fiscal_quarter: string;
  is_quantitative: boolean;
  confidence_score?: number;
  extraction_method: string;
  created_at: string;
  updated_at: string;
  // Joined
  document?: PvdDocument;
  promise_actuals?: PromiseActual[];
}

// ── Actual Result ─────────────────────────────────────────────
export interface ActualResult {
  id: string;
  company_id: string;
  document_id?: string;
  metric_name: string;
  business_unit?: string;
  fiscal_year: string;
  fiscal_quarter: string;
  actual_value?: number;
  actual_unit?: string;
  yoy_change_pct?: number;
  qoq_change_pct?: number;
  source_quote?: string;
  source_section?: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

// ── Promise–Actual Mapping ────────────────────────────────────
export interface PromiseActual {
  id: string;
  promise_id: string;
  actual_id?: string;
  company_id: string;
  delivery_status: DeliveryStatus;
  variance_pct?: number;
  variance_abs?: number;
  delivery_score?: number;
  management_explanation?: string;
  explanation_doc_id?: string;
  explanation_quarter?: string;
  explanation_fy?: string;
  llm_analysis?: string;
  analyst_notes?: string;
  mapped_at: string;
  updated_at: string;
  // Joined
  promise?: ManagementPromise;
  actual?: ActualResult;
}

// ── Auditor Comment ───────────────────────────────────────────
export type AuditorCommentType =
  | 'qualified_opinion'
  | 'adverse_opinion'
  | 'disclaimer'
  | 'emphasis_of_matter'
  | 'key_audit_matter'
  | 'internal_control_weakness'
  | 'going_concern'
  | 'other';

export interface AuditorComment {
  id: string;
  company_id: string;
  document_id: string;
  chunk_id?: string;
  comment_type: AuditorCommentType;
  severity: Severity;
  title: string;
  raw_text: string;
  interpretation?: string;
  red_flag_score?: number;
  fiscal_year: string;
  auditor_name?: string;
  auditor_firm?: string;
  is_repeat: boolean;
  prior_year_ref?: string;
  metadata: Record<string, unknown>;
  created_at: string;
  // Joined
  document?: PvdDocument;
}

// ── Related Party Transaction ─────────────────────────────────
export interface RelatedPartyTransaction {
  id: string;
  company_id: string;
  document_id: string;
  chunk_id?: string;
  fiscal_year: string;
  fiscal_quarter?: string;
  counterparty_name: string;
  counterparty_type?: string;
  relationship?: string;
  transaction_type: string;
  transaction_description?: string;
  amount_cr?: number;
  currency: string;
  is_arm_length?: boolean;
  approval_status?: string;
  red_flag_score?: number;
  red_flags?: string[];
  interpretation?: string;
  nfra_risk_signal: boolean;
  raw_text?: string;
  metadata: Record<string, unknown>;
  created_at: string;
  // Joined
  document?: PvdDocument;
}

// ── Unusual Event ─────────────────────────────────────────────
export type UnusualEventType =
  | 'fund_diversion'
  | 'evergreening'
  | 'accounting_change'
  | 'management_exit'
  | 'auditor_change'
  | 'pledge_increase'
  | 'promoter_sell'
  | 'litigation'
  | 'regulatory_action'
  | 'control_override'
  | 'related_party_anomaly'
  | 'other';

export interface UnusualEvent {
  id: string;
  company_id: string;
  document_id?: string;
  chunk_id?: string;
  event_type: UnusualEventType;
  event_date?: string;
  fiscal_year?: string;
  fiscal_quarter?: string;
  title: string;
  description: string;
  raw_text?: string;
  severity: Severity;
  risk_score?: number;
  source_type?: string;
  source_ref?: string;
  is_verified: boolean;
  analyst_note?: string;
  metadata: Record<string, unknown>;
  created_at: string;
  // Joined
  document?: PvdDocument;
}

// ── Credibility Score ─────────────────────────────────────────
export interface CredibilityScore {
  id: string;
  company_id: string;
  fiscal_year: string;
  fiscal_quarter: string;
  promises_made: number;
  promises_met: number;
  promises_missed: number;
  promises_partial: number;
  guidance_hit_rate?: number;
  delivery_score?: number;
  auditor_score?: number;
  rpt_score?: number;
  transparency_score?: number;
  consistency_score?: number;
  overall_credibility?: number;
  credibility_trend?: CredibilityTrend;
  credibility_grade?: CredibilityGrade;
  is_over_promiser: boolean;
  is_under_promiser: boolean;
  repeat_miss_flags?: string[];
  computed_at: string;
}

// ── Chat ──────────────────────────────────────────────────────
export interface ChatSession {
  id: string;
  company_id?: string;
  user_id?: string;
  title?: string;
  created_at: string;
  updated_at: string;
  company?: Company;
}

export interface SourceReference {
  chunk_id: string;
  doc_id: string;
  doc_title: string;
  doc_type: DocumentType;
  fiscal_year?: string;
  fiscal_quarter?: string;
  page?: number;
  section?: string;
  snippet: string;
  similarity?: number;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  sources: SourceReference[];
  model_used?: string;
  tokens_used?: number;
  latency_ms?: number;
  created_at: string;
}

// ── API Request/Response types ────────────────────────────────
export interface ChatRequest {
  session_id?: string;
  company_symbol?: string;
  message: string;
  fiscal_year?: string;
  fiscal_quarter?: string;
  doc_types?: DocumentType[];
}

export interface ChatResponse {
  session_id: string;
  message_id: string;
  answer: string;
  sources: SourceReference[];
  tokens_used?: number;
  latency_ms?: number;
}

export interface IngestRequest {
  company_symbol: string;
  doc_type: DocumentType;
  title: string;
  fiscal_year?: string;
  fiscal_quarter?: string;
  source_url?: string;
  file_content?: string; // base64 for upload
  text_content?: string; // pre-extracted text
  metadata?: Record<string, unknown>;
}

export interface IngestResponse {
  document_id: string;
  job_id: string;
  status: IngestionStatus;
  chunks_created?: number;
  promises_extracted?: number;
}

// ── Dashboard Summary ─────────────────────────────────────────
export interface CompanyDashboard {
  company: Company;
  credibility_scores: CredibilityScore[];
  latest_score?: CredibilityScore;
  recent_promises: ManagementPromise[];
  recent_actuals: PromiseActual[];
  auditor_comments: AuditorComment[];
  top_rpTs: RelatedPartyTransaction[];
  unusual_events: UnusualEvent[];
  guidance_hit_rate_4q?: number;
  guidance_hit_rate_8q?: number;
  guidance_hit_rate_12q?: number;
  over_under_flag?: 'over' | 'under' | 'accurate';
}

// ── Timeline Entry ────────────────────────────────────────────
export interface TimelineEntry {
  fiscal_year: string;
  fiscal_quarter: string;
  period_label: string;  // e.g. "Q3 FY26"
  promises: ManagementPromise[];
  actuals: PromiseActual[];
  credibility?: CredibilityScore;
  auditor_issues: number;
  rpt_count: number;
  red_flag_count: number;
}

// ── Insight ───────────────────────────────────────────────────
export interface Insight {
  id: string;
  type: 'guidance_trend' | 'repeat_miss' | 'auditor_risk' | 'rpt_risk' | 'unusual_pattern' | 'credibility_change';
  severity: Severity;
  title: string;
  body: string;
  supporting_data?: Record<string, unknown>;
  created_at: string;
}
