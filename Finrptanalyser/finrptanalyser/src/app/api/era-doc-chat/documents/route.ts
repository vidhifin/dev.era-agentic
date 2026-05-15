/**
 * GET /api/era-doc-chat/documents?symbol=TCS
 * Proxies to http://localhost:5050/api/doc-chat/documents?symbol=TCS
 */
import { NextRequest, NextResponse } from 'next/server';

const ERA_BASE = process.env.ERA_SERVER_URL ?? 'http://localhost:5050';

export async function GET(req: NextRequest) {
  try {
    const symbol = req.nextUrl.searchParams.get('symbol') ?? '';
    const upstream = await fetch(
      `${ERA_BASE}/api/doc-chat/documents?symbol=${encodeURIComponent(symbol)}`,
      { cache: 'no-store' }
    );
    const data = await upstream.json();
    return NextResponse.json(data, { status: upstream.status });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ error: 'ERA server unreachable', detail: message }, { status: 502 });
  }
}
