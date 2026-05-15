// ============================================================
// Learn Articles API Route
// GET /api/learn/articles         → list (no content_html)
// GET /api/learn/articles?slug=X  → single article with full content
// GET /api/learn/articles?category=X → filtered list
// ============================================================
import { NextRequest, NextResponse } from 'next/server';
import { getPvdSupabaseClient } from '@/lib/promise-tracker/supabase-client';

const LIST_SELECT =
  'id, slug, title, subtitle, category, read_time_mins, excerpt, featured_quote, featured_quote_author, featured_quote_source, tags, published_at';

export async function GET(request: NextRequest) {
  try {
    const { searchParams } = new URL(request.url);
    const slug     = searchParams.get('slug');
    const category = searchParams.get('category');
    const db       = getPvdSupabaseClient();

    // ── Single article by slug ──────────────────────────────
    if (slug) {
      const { data, error } = await db
        .from('learn_articles')
        .select('*')
        .eq('slug', slug)
        .eq('is_published', true)
        .single();

      if (error || !data) {
        return NextResponse.json({ error: 'Article not found' }, { status: 404 });
      }

      return NextResponse.json({ article: data });
    }

    // ── Article list ────────────────────────────────────────
    let query = db
      .from('learn_articles')
      .select(LIST_SELECT)
      .eq('is_published', true)
      .order('published_at', { ascending: false });

    if (category && category !== 'all') {
      query = query.eq('category', category);
    }

    const { data, error } = await query;

    if (error) {
      console.error('[LearnArticles] DB error:', error);
      return NextResponse.json({ error: 'Failed to fetch articles' }, { status: 500 });
    }

    return NextResponse.json({ articles: data ?? [] });
  } catch (err) {
    console.error('[LearnArticles] Unexpected error:', err);
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 });
  }
}

// ── POST: Create / update an article (service-role only) ────
export async function POST(request: NextRequest) {
  try {
    const body = await request.json();
    const db   = getPvdSupabaseClient();

    const {
      slug, title, subtitle, category, read_time_mins,
      content_html, excerpt, featured_quote, featured_quote_author,
      featured_quote_source, tags, is_published,
    } = body;

    if (!slug || !title || !category || !content_html || !excerpt) {
      return NextResponse.json(
        { error: 'Missing required fields: slug, title, category, content_html, excerpt' },
        { status: 400 }
      );
    }

    const { data, error } = await db
      .from('learn_articles')
      .upsert(
        {
          slug, title, subtitle, category,
          read_time_mins: read_time_mins ?? 5,
          content_html, excerpt,
          featured_quote:        featured_quote        ?? null,
          featured_quote_author: featured_quote_author ?? null,
          featured_quote_source: featured_quote_source ?? null,
          tags:         tags         ?? [],
          is_published: is_published ?? false,
          published_at: is_published ? new Date().toISOString() : null,
        },
        { onConflict: 'slug' }
      )
      .select()
      .single();

    if (error) {
      console.error('[LearnArticles] Upsert error:', error);
      return NextResponse.json({ error: 'Failed to save article' }, { status: 500 });
    }

    return NextResponse.json({ article: data }, { status: 201 });
  } catch (err) {
    console.error('[LearnArticles] POST error:', err);
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 });
  }
}
