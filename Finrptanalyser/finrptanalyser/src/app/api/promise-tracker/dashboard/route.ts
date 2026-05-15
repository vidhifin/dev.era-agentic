// ============================================================
// API Route: GET /api/promise-tracker/dashboard
// Returns full dashboard data for a company
// ============================================================
import { NextRequest, NextResponse } from 'next/server';
import {
  getPvdSupabaseClient,
  getOrCreateCompany,
  getCredibilityScores,
  getGuidanceHitRate,
} from '@/lib/promise-tracker/supabase-client';
import { generateKeyInsights } from '@/lib/promise-tracker/chains/insight-generator';
import type { CompanyDashboard } from '@/lib/promise-tracker/types';

export async function GET(req: NextRequest) {
  const symbol   = req.nextUrl.searchParams.get('symbol');
  const quarters = parseInt(req.nextUrl.searchParams.get('quarters') ?? '8');

  if (!symbol) return NextResponse.json({ error: 'symbol is required' }, { status: 400 });

  // Graceful degradation when Supabase is not configured
  // Return a minimal empty dashboard so the Chat (RAG) tab still works
  let db;
  try {
    db = getPvdSupabaseClient();
  } catch {
    const emptyCo = { id: '', symbol: symbol.toUpperCase(), name: symbol.toUpperCase() };
    const emptyDashboard: Partial<CompanyDashboard> = {
      company:           emptyCo as CompanyDashboard['company'],
      credibility_scores: [],
      recent_promises:   [],
      recent_actuals:    [],
      auditor_comments:  [],
      top_rpTs:          [],
      unusual_events:    [],
    };
    return NextResponse.json({ dashboard: emptyDashboard, insights: [] });
  }

  try {
    const company = await getOrCreateCompany(symbol.toUpperCase());
    if (!company) return NextResponse.json({ error: `Company ${symbol} not found` }, { status: 404 });

    const [
      credScores,
      { data: recentPromises },
      { data: recentActuals },
      { data: auditorComments },
      { data: topRPTs },
      { data: unusualEvents },
      hitRate4q,
      hitRate8q,
      hitRate12q,
    ] = await Promise.all([
      getCredibilityScores(company.id, quarters),
      db.from('pvd_promises')
        .select('*, pvd_documents(title, doc_type, fiscal_year, fiscal_quarter)')
        .eq('company_id', company.id)
        .order('fiscal_year', { ascending: false })
        .order('fiscal_quarter', { ascending: false })
        .limit(50),
      db.from('pvd_promise_actuals')
        .select(`*,
          promise:pvd_promises(*, pvd_documents(title)),
          actual:pvd_actuals(*)
        `)
        .eq('company_id', company.id)
        .order('mapped_at', { ascending: false })
        .limit(50),
      db.from('pvd_auditor_comments')
        .select('*, pvd_documents(title, fiscal_year)')
        .eq('company_id', company.id)
        .order('fiscal_year', { ascending: false })
        .limit(20),
      db.from('pvd_related_party_transactions')
        .select('*, pvd_documents(title, fiscal_year)')
        .eq('company_id', company.id)
        .order('red_flag_score', { ascending: false })
        .limit(20),
      db.from('pvd_unusual_events')
        .select('*')
        .eq('company_id', company.id)
        .order('created_at', { ascending: false })
        .limit(10),
      getGuidanceHitRate(company.id, 4),
      getGuidanceHitRate(company.id, 8),
      getGuidanceHitRate(company.id, 12),
    ]);

    const latestHitRate = hitRate4q?.hit_rate_pct ?? null;
    const overUnderFlag =
      latestHitRate === null  ? undefined :
      latestHitRate < 40      ? 'over' :
      latestHitRate > 90      ? 'under' : 'accurate';

    const dashboard: CompanyDashboard = {
      company,
      credibility_scores: credScores,
      latest_score:       credScores[0],
      recent_promises:    (recentPromises ?? []) as CompanyDashboard['recent_promises'],
      recent_actuals:     (recentActuals ?? []) as CompanyDashboard['recent_actuals'],
      auditor_comments:   (auditorComments ?? []) as CompanyDashboard['auditor_comments'],
      top_rpTs:           (topRPTs ?? []) as CompanyDashboard['top_rpTs'],
      unusual_events:     (unusualEvents ?? []) as CompanyDashboard['unusual_events'],
      guidance_hit_rate_4q:  hitRate4q?.hit_rate_pct,
      guidance_hit_rate_8q:  hitRate8q?.hit_rate_pct,
      guidance_hit_rate_12q: hitRate12q?.hit_rate_pct,
      over_under_flag:    overUnderFlag,
    };

    let insights: Awaited<ReturnType<typeof generateKeyInsights>> = [];
    if (recentActuals && recentActuals.length > 0) {
      insights = await generateKeyInsights({
        company,
        credibilityScores: credScores,
        recentPromises: (recentPromises ?? []) as Parameters<typeof generateKeyInsights>[0]['recentPromises'],
        recentActuals: (recentActuals ?? []) as Parameters<typeof generateKeyInsights>[0]['recentActuals'],
        auditorComments: (auditorComments ?? []) as Parameters<typeof generateKeyInsights>[0]['auditorComments'],
        rpTs: (topRPTs ?? []) as Parameters<typeof generateKeyInsights>[0]['rpTs'],
        unusualEvents: (unusualEvents ?? []) as Parameters<typeof generateKeyInsights>[0]['unusualEvents'],
      });
    }

    return NextResponse.json({ dashboard, insights });

  } catch (err) {
    console.error('[Dashboard API]', err);
    return NextResponse.json(
      { error: err instanceof Error ? err.message : 'Server error' },
      { status: 500 }
    );
  }
}
