// ============================================================
// API Route: GET /api/promise-tracker/documents
// Returns indexed documents for a company
// ============================================================
import { NextRequest, NextResponse } from 'next/server';
import { getPvdSupabaseClient } from '@/lib/promise-tracker/supabase-client';

export async function GET(req: NextRequest) {
  const companyId = req.nextUrl.searchParams.get('company_id');
  const symbol    = req.nextUrl.searchParams.get('symbol');
  const docType   = req.nextUrl.searchParams.get('doc_type');

  const db = getPvdSupabaseClient();

  let compId = companyId;
  if (!compId && symbol) {
    const { data: co } = await db
      .from('pvd_companies')
      .select('id')
      .eq('symbol', symbol.toUpperCase())
      .maybeSingle();
    compId = co?.id;
  }

  if (!compId) return NextResponse.json({ documents: [] });

  let q = db
    .from('pvd_documents')
    .select('*')
    .eq('company_id', compId)
    .order('created_at', { ascending: false });

  if (docType) q = q.eq('doc_type', docType);

  const { data, error } = await q;
  if (error) return NextResponse.json({ error: error.message }, { status: 500 });
  return NextResponse.json({ documents: data ?? [] });
}
