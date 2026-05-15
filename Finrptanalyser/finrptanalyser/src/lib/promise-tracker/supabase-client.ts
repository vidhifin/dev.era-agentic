// ============================================================
// Promise vs Delivery Tracker — Supabase Client
// FinRptAnalyser
// ============================================================
import { createClient, SupabaseClient } from '@supabase/supabase-js';

let _client: SupabaseClient | null = null;

export function getPvdSupabaseClient(): SupabaseClient {
  if (_client) return _client;

  const url  = process.env.NEXT_PUBLIC_SUPABASE_URL!;
  const key  = process.env.SUPABASE_SERVICE_ROLE_KEY ?? process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!;

  if (!url || !key) {
    throw new Error('[PvdSupabase] Missing NEXT_PUBLIC_SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY env vars');
  }

  _client = createClient(url, key, {
    auth: { persistSession: false },
    db:   { schema: 'public' },
  });

  return _client;
}

// Shorthand helpers
export const supabase = () => getPvdSupabaseClient();

// ── Typed query helpers ───────────────────────────────────────

/** Look up a company by symbol (case-insensitive). Creates one if upsert=true. */
export async function getOrCreateCompany(
  symbol: string,
  name?: string,
  upsert = false
) {
  const db = getPvdSupabaseClient();
  const upper = symbol.toUpperCase();

  const { data, error } = await db
    .from('pvd_companies')
    .select('*')
    .eq('symbol', upper)
    .maybeSingle();

  if (error) throw error;
  if (data) return data;
  if (!upsert) return null;

  const { data: created, error: ce } = await db
    .from('pvd_companies')
    .insert({ symbol: upper, name: name ?? upper, exchange: 'NSE' })
    .select()
    .single();

  if (ce) throw ce;
  return created;
}

/** Fetch documents for a company, optionally filtered by type/period */
export async function getDocuments(
  companyId: string,
  opts?: { doc_type?: string; fiscal_year?: string; fiscal_quarter?: string; limit?: number }
) {
  const db = getPvdSupabaseClient();
  let q = db
    .from('pvd_documents')
    .select('*')
    .eq('company_id', companyId)
    .eq('ingestion_status', 'completed')
    .order('period_end_date', { ascending: false });

  if (opts?.doc_type)       q = q.eq('doc_type', opts.doc_type);
  if (opts?.fiscal_year)    q = q.eq('fiscal_year', opts.fiscal_year);
  if (opts?.fiscal_quarter) q = q.eq('fiscal_quarter', opts.fiscal_quarter);
  if (opts?.limit)          q = q.limit(opts.limit);

  const { data, error } = await q;
  if (error) throw error;
  return data ?? [];
}

/** Run the vector similarity search RPC */
export async function matchChunks(params: {
  query_embedding: number[];
  match_threshold?: number;
  match_count?: number;
  filter_company?: string;
  filter_doc_type?: string[];
  filter_section?: string[];
}) {
  const db = getPvdSupabaseClient();
  const { data, error } = await db.rpc('pvd_match_chunks', {
    query_embedding:  params.query_embedding,
    match_threshold:  params.match_threshold  ?? 0.40,
    match_count:      params.match_count      ?? 10,
    filter_company:   params.filter_company   ?? null,
    filter_doc_type:  params.filter_doc_type  ?? null,
    filter_section:   params.filter_section   ?? null,
  });

  if (error) throw error;
  return (data ?? []) as Array<{
    id: string;
    document_id: string;
    company_id: string;
    content: string;
    section_type: string;
    section_title: string;
    page_number: number;
    similarity: number;
    metadata: Record<string, unknown>;
  }>;
}

/** Fetch credibility scores for a company over N quarters */
export async function getCredibilityScores(companyId: string, limit = 12) {
  const db = getPvdSupabaseClient();
  const { data, error } = await db
    .from('pvd_credibility_scores')
    .select('*')
    .eq('company_id', companyId)
    .order('fiscal_year', { ascending: false })
    .order('fiscal_quarter', { ascending: false })
    .limit(limit);

  if (error) throw error;
  return data ?? [];
}

/** Call guidance hit rate SQL function */
export async function getGuidanceHitRate(companyId: string, quarters = 4) {
  const db = getPvdSupabaseClient();
  const { data, error } = await db.rpc('pvd_guidance_hit_rate', {
    p_company_id: companyId,
    p_quarters:   quarters,
  });
  if (error) throw error;
  return data?.[0] ?? null;
}
