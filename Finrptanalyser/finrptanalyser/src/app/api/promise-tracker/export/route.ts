// ============================================================
// API Route: GET /api/promise-tracker/export
// Export dashboard data as PDF using jsPDF + autoTable
// ============================================================
import { NextRequest, NextResponse } from 'next/server';
import {
  getPvdSupabaseClient,
  getOrCreateCompany,
  getCredibilityScores,
  getGuidanceHitRate,
} from '@/lib/promise-tracker/supabase-client';

export async function GET(req: NextRequest) {
  const symbol = req.nextUrl.searchParams.get('symbol');
  if (!symbol) return NextResponse.json({ error: 'symbol required' }, { status: 400 });

  try {
    const db = getPvdSupabaseClient();
    const company = await getOrCreateCompany(symbol.toUpperCase());
    if (!company) return NextResponse.json({ error: 'Company not found' }, { status: 404 });

    const [credScores, hitRate, { data: auditorComments }, { data: rpTs }] = await Promise.all([
      getCredibilityScores(company.id, 8),
      getGuidanceHitRate(company.id, 8),
      db.from('pvd_auditor_comments')
        .select('*')
        .eq('company_id', company.id)
        .order('fiscal_year', { ascending: false })
        .limit(10),
      db.from('pvd_related_party_transactions')
        .select('*')
        .eq('company_id', company.id)
        .order('red_flag_score', { ascending: false })
        .limit(10),
    ]);

    // Build PDF-ready JSON (client-side jsPDF will render it)
    // We return structured data that the frontend uses to generate PDF
    const exportData = {
      generated_at: new Date().toISOString(),
      company: {
        name:     company.name,
        symbol:   company.symbol,
        exchange: company.exchange,
        sector:   company.sector,
      },
      summary: {
        guidance_hit_rate_8q: hitRate?.hit_rate_pct,
        latest_grade:         credScores[0]?.credibility_grade,
        overall_credibility:  credScores[0]?.overall_credibility,
        promises_made_8q:     credScores.slice(0, 8).reduce((s, c) => s + c.promises_made, 0),
        promises_met_8q:      credScores.slice(0, 8).reduce((s, c) => s + c.promises_met, 0),
      },
      credibility_timeline: credScores.map(s => ({
        period:              `${s.fiscal_quarter} ${s.fiscal_year}`,
        grade:               s.credibility_grade,
        hit_rate:            s.guidance_hit_rate,
        overall:             s.overall_credibility,
        promises:            s.promises_made,
        met:                 s.promises_met,
        missed:              s.promises_missed,
      })),
      auditor_issues: (auditorComments ?? []).map(c => ({
        fiscal_year:  c.fiscal_year,
        type:         c.comment_type,
        severity:     c.severity,
        title:        c.title,
        interpretation: c.interpretation,
        red_flag_score: c.red_flag_score,
      })),
      top_rpts: (rpTs ?? []).map(r => ({
        fiscal_year:   r.fiscal_year,
        counterparty:  r.counterparty_name,
        type:          r.transaction_type,
        amount_cr:     r.amount_cr,
        red_flag_score: r.red_flag_score,
        interpretation: r.interpretation,
      })),
    };

    return NextResponse.json(exportData);

  } catch (err) {
    return NextResponse.json(
      { error: err instanceof Error ? err.message : 'Export failed' },
      { status: 500 }
    );
  }
}
