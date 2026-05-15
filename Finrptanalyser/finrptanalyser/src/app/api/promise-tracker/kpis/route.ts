// ============================================================
// API Route: GET /api/promise-tracker/kpis
// Returns extracted KPIs for a company, with grounding info
// ============================================================
import { NextRequest, NextResponse } from 'next/server';
import { getPvdSupabaseClient } from '@/lib/promise-tracker/supabase-client';

export async function GET(req: NextRequest) {
  const sp = req.nextUrl.searchParams;
  const companySymbol = sp.get('symbol');
  const fiscalYear    = sp.get('fiscal_year');
  const metricName    = sp.get('metric');
  const groundedOnly  = sp.get('grounded_only') === 'true';

  if (!companySymbol) {
    return NextResponse.json({ error: 'symbol required' }, { status: 400 });
  }

  const db = getPvdSupabaseClient();

  // Resolve company_id from symbol
  const { data: company } = await db
    .from('pvd_companies')
    .select('id')
    .eq('symbol', companySymbol.toUpperCase())
    .single();

  if (!company) {
    return NextResponse.json({ error: `Company '${companySymbol}' not found` }, { status: 404 });
  }

  let query = db
    .from('pvd_kpis')
    .select(`
      id, metric_name, business_unit, period, period_type,
      value, unit, yoy_change_pct, qoq_change_pct,
      raw_quote, is_actual, fiscal_year, fiscal_quarter,
      is_grounded, char_start, char_end, match_quality,
      created_at,
      pvd_documents!inner(id, title, doc_type, fiscal_year, fiscal_quarter)
    `)
    .eq('company_id', company.id)
    .order('fiscal_year', { ascending: false })
    .order('metric_name');

  if (fiscalYear) query = query.eq('fiscal_year', fiscalYear);
  if (metricName) query = query.ilike('metric_name', `%${metricName}%`);
  if (groundedOnly) query = query.eq('is_grounded', true);

  const { data, error } = await query.limit(500);

  if (error) {
    return NextResponse.json({ error: error.message }, { status: 500 });
  }

  // Group by metric for easy consumption
  const grouped: Record<string, unknown[]> = {};
  for (const row of data ?? []) {
    const key = row.metric_name as string;
    if (!grouped[key]) grouped[key] = [];
    grouped[key].push(row);
  }

  return NextResponse.json({
    symbol:  companySymbol.toUpperCase(),
    count:   (data ?? []).length,
    grounded_pct: data?.length
      ? Math.round((data.filter(r => r.is_grounded).length / data.length) * 100)
      : 0,
    by_metric: grouped,
    rows:    data ?? [],
  });
}
