// ============================================================
// API Route: GET /api/promise-tracker/discover?symbol=ITC
// Discovers available documents for a company from BSE/NSE
// ============================================================
import { NextRequest, NextResponse } from 'next/server';
import { discoverDocuments } from '@/lib/promise-tracker/document-discovery';

export async function GET(req: NextRequest) {
  const symbol = req.nextUrl.searchParams.get('symbol');

  if (!symbol?.trim()) {
    return NextResponse.json({ error: 'symbol is required' }, { status: 400 });
  }

  try {
    const result = await discoverDocuments(symbol.toUpperCase().trim());
    return NextResponse.json(result);
  } catch (err) {
    console.error('[Discover API]', err);
    return NextResponse.json(
      { error: err instanceof Error ? err.message : 'Failed to discover documents' },
      { status: 500 }
    );
  }
}
