/**
 * POST /api/era-doc-chat/upload
 * Proxies multipart form data to http://localhost:5050/api/doc-chat/upload
 * Accepts PDF, audio (mp3/m4a/wav/webm/ogg), video (mp4)
 */
import { NextRequest, NextResponse } from 'next/server';

const ERA_BASE = process.env.ERA_SERVER_URL ?? 'http://localhost:5050';

// Allow large uploads (audio/video can be sizeable)
export const maxDuration = 120; // seconds

export async function POST(req: NextRequest) {
  try {
    // Forward raw multipart body directly to ERA server
    const contentType = req.headers.get('content-type') ?? '';
    const body = await req.arrayBuffer();

    const upstream = await fetch(`${ERA_BASE}/api/doc-chat/upload`, {
      method:  'POST',
      headers: { 'content-type': contentType },
      body:    body,
      // @ts-expect-error — Node fetch supports duplex
      duplex:  'half',
    });

    const data = await upstream.json();
    return NextResponse.json(data, { status: upstream.status });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ error: 'ERA server unreachable', detail: message }, { status: 502 });
  }
}
