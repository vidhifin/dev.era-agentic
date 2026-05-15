/**
 * POST /api/era-doc-chat/ingest-url
 * Proxies { symbol, url, doc_type?, label? } to http://localhost:5050/api/doc-chat/ingest-url
 * yt-dlp downloads the video/audio on the ERA server, Whisper transcribes it.
 */
import { NextRequest, NextResponse } from 'next/server';

const ERA_BASE = process.env.ERA_SERVER_URL ?? 'http://localhost:5050';

// Video downloads + Whisper can take a while for long recordings
export const maxDuration = 300; // 5 minutes

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();

    const upstream = await fetch(`${ERA_BASE}/api/doc-chat/ingest-url`, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify(body),
      // @ts-expect-error — Node fetch supports signal/timeout via undici
      signal:  AbortSignal.timeout(290_000),
    });

    const data = await upstream.json();
    return NextResponse.json(data, { status: upstream.status });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ error: 'ERA server unreachable', detail: message }, { status: 502 });
  }
}
