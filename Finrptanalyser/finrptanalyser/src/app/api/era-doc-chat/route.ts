/**
 * /api/era-doc-chat — Next.js proxy to the ERA doc-chat RAG service (port 5050)
 *
 * POST  /api/era-doc-chat         → POST  http://localhost:5050/api/doc-chat
 * GET   /api/era-doc-chat/status  → GET   http://localhost:5050/api/doc-chat/status?symbol=X
 */

import { NextRequest, NextResponse } from 'next/server';

const ERA_BASE = process.env.ERA_SERVER_URL ?? 'http://localhost:5050';

// ── POST — RAG query ──────────────────────────────────────────────────────────
export async function POST(req: NextRequest) {
  try {
    const body = await req.json();

    const upstream = await fetch(`${ERA_BASE}/api/doc-chat`, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify(body),
      // Next.js 15: disable caching for dynamic RAG responses
      cache:   'no-store',
    });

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
      { error: 'Failed to reach ERA doc-chat service', detail: message },
      { status: 502 }
    );
  }
}

// ── GET — doc status check ────────────────────────────────────────────────────
export async function GET(req: NextRequest) {
  try {
    const symbol = req.nextUrl.searchParams.get('symbol') ?? '';

    const upstream = await fetch(
      `${ERA_BASE}/api/doc-chat/status?symbol=${encodeURIComponent(symbol)}`,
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
      { error: 'Failed to reach ERA doc-chat service', detail: message },
      { status: 502 }
    );
  }
}
