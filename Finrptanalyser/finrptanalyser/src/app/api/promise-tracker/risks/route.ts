// ============================================================
// API Route: GET /api/promise-tracker/risks
// Returns extracted risks for a company, with grounding info
// ============================================================
import { NextRequest, NextResponse } from 'next/server';
import { getPvdSupabaseClient } from '@/lib/promise-tracker/supabase-client';

export async function GET(req: NextRequest) {
  const sp = req.nextUrl.searchParams;
  const companySymbol = sp.get('symbol');
  const fiscalYear    = sp.get('fiscal_year');
  const category      = sp.get('category');
  const severity      = sp.get('severity');

  if (!companySymbol) {
    return NextResponse.json({ error: 'symbol required' }, { status: 400 });
  }

  const db = getPvdSupabaseClient();

  const { data: company } = await db
    .from('pvd_companies')
    .select('id')
    .eq('symbol', companySymbol.toUpperCase())
    .single();

  if (!company) {
    return NextResponse.json({ error: `Company '${companySymbol}' not found` }, { status: 404 });
  }

  let query = db
    .from('pvd_risks')
    .select(`
      id, risk_category, severity, title, description,
      raw_quote, affected_segment, is_new_risk, mitigation_mentioned,
      fiscal_year, fiscal_quarter,
      is_grounded, char_start, char_end, match_quality,
      created_at,
      pvd_documents!inner(id, title, doc_type)
    `)
    .eq('company_id', company.id)
    .order('severity', { ascending: false })
    .order('fiscal_year', { ascending: false });

  if (fiscalYear) query = query.eq('fiscal_year', fiscalYear);
  if (category)   query = query.eq('risk_category', category);
  if (severity)   query = query.eq('severity', severity);

  const { data, error } = await query.limit(200);

  if (error) {
    return NextResponse.json({ error: error.message }, { status: 500 });
  }

  // Group by category
  const by_category: Record<string, unknown[]> = {};
  for (const row of data ?? []) {
    const key = row.risk_category as string;
    if (!by_category[key]) by_category[key] = [];
    by_category[key].push(row);
  }

  const severityOrder = { critical: 4, high: 3, medium: 2, low: 1 };
  const sorted = [...(data ?? [])].sort((a, b) =>
    (severityOrder[b.severity as keyof typeof severityOrder] ?? 0) -
    (severityOrder[a.severity as keyof typeof severityOrder] ?? 0)
  );

  return NextResponse.json({
    symbol:      companySymbol.toUpperCase(),
    count:       sorted.length,
    by_category,
    rows:        sorted,
  });
}
