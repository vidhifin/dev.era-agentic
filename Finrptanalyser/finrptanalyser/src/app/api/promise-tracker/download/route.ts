// ============================================================
// API Route: POST /api/promise-tracker/download
// Server-side PDF download + text extraction proxy
// (browsers can't fetch BSE/NSE PDFs directly due to CORS)
// ============================================================
import { NextRequest, NextResponse } from 'next/server';
import { downloadAndExtractText } from '@/lib/promise-tracker/document-discovery';

export async function POST(req: NextRequest) {
  try {
    const { url, title } = (await req.json()) as { url: string; title?: string };

    if (!url?.trim()) {
      return NextResponse.json({ error: 'url is required' }, { status: 400 });
    }

    console.log(`[Download] Fetching: ${title ?? url}`);
    const result = await downloadAndExtractText(url);

    return NextResponse.json({
      text_content: result.text,
      page_count:   result.page_count,
      char_count:   result.text.length,
    });

  } catch (err) {
    console.error('[Download API]', err);
    return NextResponse.json(
      { error: err instanceof Error ? err.message : 'Download or extraction failed' },
      { status: 500 }
    );
  }
}
