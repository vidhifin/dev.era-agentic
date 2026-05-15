/**
 * /api/era-promise-score — Next.js proxy to ERA promise-score service (port 5050)
 *
 * GET /api/era-promise-score?symbol=BEL&promise_year=2024&delivery_year=2025
 *   → GET http://localhost:5050/promise-score/BEL?promise_year=2024&delivery_year=2025
 */

import { NextRequest, NextResponse } from 'next/server';

// Allow up to 120 s — LLM scoring takes ~30-60 s for 10-15 promises
export const maxDuration = 120;

const ERA_BASE = process.env.ERA_SERVER_URL ?? 'http://localhost:5050';

export async function GET(req: NextRequest) {
  const { searchParams } = req.nextUrl;
  const symbol       = searchParams.get('symbol') ?? '';
  const promiseYear  = searchParams.get('promise_year') ?? '2024';
  const deliveryYear = searchParams.get('delivery_year') ?? '2025';

  if (!symbol) {
    return NextResponse.json({ error: 'symbol is required' }, { status: 400 });
  }

  try {
    const upstream = await fetch(
      `${ERA_BASE}/promise-score/${encodeURIComponent(symbol)}?promise_year=${promiseYear}&delivery_year=${deliveryYear}`,
      { cache: 'no-store' }
    );

    if (!upstream.ok) {
      const text = await upstream.text();
      return NextResponse.json(
        { error: `ERA server error: ${upstream.status}`, detail: text },
        { status: upstream.status }
      );
    }

    const data = await upstream.json();
    return NextResponse.json(data);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json(
      { error: 'Failed to reach ERA promise-score service', detail: message },
      { status: 502 }
    );
  }
}
