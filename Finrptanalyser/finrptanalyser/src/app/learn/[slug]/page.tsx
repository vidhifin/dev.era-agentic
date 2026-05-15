// ============================================================
// /learn/[slug] — Full Article Reader
// Server component — SSR for SEO + social sharing
// FinRptAnalyser Knowledge Hub
// ============================================================
import { notFound } from 'next/navigation';
import type { Metadata } from 'next';
import Link from 'next/link';
import { getPvdSupabaseClient } from '@/lib/promise-tracker/supabase-client';
import { Navbar } from '@/components/Navbar';
import { ArrowLeft, Clock, Quote, ExternalLink, BookOpen, Share2 } from 'lucide-react';

// ── Category styling ─────────────────────────────────────────
const CAT: Record<string, { label: string; text: string; bg: string; border: string }> = {
  'financial-statements': {
    label:  'Financial Statements',
    text:   'text-indigo-700',
    bg:     'bg-indigo-50',
    border: 'border-indigo-100',
  },
  'valuation': {
    label:  'Valuation',
    text:   'text-violet-700',
    bg:     'bg-violet-50',
    border: 'border-violet-100',
  },
  'investment-philosophy': {
    label:  'Investment Philosophy',
    text:   'text-emerald-700',
    bg:     'bg-emerald-50',
    border: 'border-emerald-100',
  },
  'equity-research': {
    label:  'Equity Research',
    text:   'text-orange-700',
    bg:     'bg-orange-50',
    border: 'border-orange-100',
  },
  'market-concepts': {
    label:  'Market Concepts',
    text:   'text-gray-700',
    bg:     'bg-gray-100',
    border: 'border-gray-200',
  },
};

// ── Types ────────────────────────────────────────────────────
type ArticleRow = {
  id: string;
  slug: string;
  title: string;
  subtitle: string | null;
  category: string;
  read_time_mins: number;
  content_html: string;
  excerpt: string;
  featured_quote: string | null;
  featured_quote_author: string | null;
  featured_quote_source: string | null;
  tags: string[];
  published_at: string;
};

// ── Dynamic metadata for SEO ─────────────────────────────────
export async function generateMetadata({
  params,
}: {
  params: Promise<{ slug: string }>;
}): Promise<Metadata> {
  const { slug } = await params;
  const db = getPvdSupabaseClient();
  const { data } = await db
    .from('learn_articles')
    .select('title, excerpt, category')
    .eq('slug', slug)
    .eq('is_published', true)
    .single();

  if (!data) return { title: 'Article not found' };

  return {
    title: `${data.title} — FinRptAnalyser`,
    description: data.excerpt,
    openGraph: {
      title: data.title,
      description: data.excerpt,
      type: 'article',
    },
  };
}

// ── Page component ───────────────────────────────────────────
export default async function ArticlePage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  const db = getPvdSupabaseClient();

  const { data: article, error } = await db
    .from('learn_articles')
    .select('*')
    .eq('slug', slug)
    .eq('is_published', true)
    .single<ArticleRow>();

  if (error || !article) notFound();

  const config = CAT[article.category];

  // Fetch related articles (same category, excluding current)
  const { data: related } = await db
    .from('learn_articles')
    .select('slug, title, category, read_time_mins, excerpt')
    .eq('category', article.category)
    .eq('is_published', true)
    .neq('slug', slug)
    .limit(2);

  const linkedInUrl = `https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(
    `https://finrptanalyser.com/learn/${article.slug}`
  )}`;

  const publishedDate = article.published_at
    ? new Date(article.published_at).toLocaleDateString('en-IN', {
        day: 'numeric',
        month: 'long',
        year: 'numeric',
      })
    : null;

  return (
    <div className="min-h-screen bg-[#f5f6f8]">
      <Navbar />

      <div className="mx-auto max-w-3xl px-4 py-8">
        {/* ── Back navigation ─────────────────────────────── */}
        <Link
          href="/learn"
          className="inline-flex items-center gap-1.5 text-sm text-gray-500 hover:text-indigo-600 mb-6 transition-colors group"
        >
          <ArrowLeft className="w-4 h-4 group-hover:-translate-x-0.5 transition-transform" />
          Back to Learn
        </Link>

        {/* ── Article header card ─────────────────────────── */}
        <div className="bg-white rounded-xl border border-[#e1e4e8] px-8 pt-8 pb-6 mb-5">
          {/* Category + read time */}
          <div className="flex items-center gap-3 mb-5 flex-wrap">
            <span
              className={`inline-flex items-center text-xs font-semibold px-3 py-1.5 rounded-full border
                ${config?.bg ?? 'bg-gray-100'}
                ${config?.text ?? 'text-gray-700'}
                ${config?.border ?? 'border-gray-200'}`}
            >
              {config?.label ?? article.category}
            </span>
            <span className="flex items-center gap-1 text-xs text-gray-400">
              <Clock className="w-3.5 h-3.5" />
              {article.read_time_mins} min read
            </span>
            {publishedDate && (
              <span className="text-xs text-gray-400">{publishedDate}</span>
            )}
          </div>

          {/* Title */}
          <h1 className="text-2xl font-bold text-[#1a1f36] mb-3 leading-tight">
            {article.title}
          </h1>

          {/* Subtitle */}
          {article.subtitle && (
            <p className="text-gray-500 text-base leading-relaxed">
              {article.subtitle}
            </p>
          )}
        </div>

        {/* ── Featured quote ──────────────────────────────── */}
        {article.featured_quote && (
          <div className="bg-indigo-50 border border-indigo-100 rounded-xl px-6 py-5 mb-5 flex gap-4">
            <Quote className="w-5 h-5 text-indigo-400 flex-shrink-0 mt-0.5" />
            <div>
              <p className="text-indigo-900 font-medium italic leading-relaxed mb-2 text-[0.95rem]">
                &ldquo;{article.featured_quote}&rdquo;
              </p>
              <p className="text-indigo-600 text-sm font-semibold">
                — {article.featured_quote_author}
              </p>
              {article.featured_quote_source && (
                <p className="text-indigo-400 text-xs mt-0.5">
                  {article.featured_quote_source}
                </p>
              )}
            </div>
          </div>
        )}

        {/* ── Article content ─────────────────────────────── */}
        <div className="bg-white rounded-xl border border-[#e1e4e8] px-8 py-8 mb-5">
          <div
            className="article-prose"
            dangerouslySetInnerHTML={{ __html: article.content_html }}
          />
        </div>

        {/* ── Tags ────────────────────────────────────────── */}
        {article.tags?.length > 0 && (
          <div className="flex flex-wrap gap-2 mb-5">
            {article.tags.map((tag: string) => (
              <span
                key={tag}
                className="text-xs text-gray-500 bg-white border border-[#e1e4e8] px-3 py-1 rounded-full"
              >
                {tag}
              </span>
            ))}
          </div>
        )}

        {/* ── Share on LinkedIn ────────────────────────────── */}
        <div className="bg-white rounded-xl border border-[#e1e4e8] px-6 py-5 mb-8 flex items-center justify-between gap-4">
          <div>
            <p className="text-sm font-semibold text-[#1a1f36] flex items-center gap-2">
              <Share2 className="w-4 h-4 text-gray-400" />
              Found this useful?
            </p>
            <p className="text-xs text-gray-500 mt-0.5 ml-6">
              Share it with your network on LinkedIn
            </p>
          </div>
          <a
            href={linkedInUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="flex-shrink-0 flex items-center gap-2 bg-[#0077b5] text-white text-sm font-semibold px-4 py-2 rounded-lg hover:bg-[#005e94] transition-colors shadow-sm"
          >
            <ExternalLink className="w-4 h-4" />
            Share
          </a>
        </div>

        {/* ── Related articles ─────────────────────────────── */}
        {related && related.length > 0 && (
          <div>
            <h2 className="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">
              More in {config?.label ?? article.category}
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {related.map((rel) => (
                <Link
                  key={rel.slug}
                  href={`/learn/${rel.slug}`}
                  className="group bg-white rounded-xl border border-[#e1e4e8] p-5 hover:shadow-md hover:border-indigo-200 transition-all"
                >
                  <div className="flex items-center gap-1 text-xs text-gray-400 mb-2">
                    <Clock className="w-3 h-3" />
                    {rel.read_time_mins} min read
                  </div>
                  <p className="text-sm font-semibold text-[#1a1f36] group-hover:text-indigo-700 transition-colors leading-snug mb-2">
                    {rel.title}
                  </p>
                  <p className="text-xs text-gray-500 line-clamp-2 leading-relaxed">
                    {rel.excerpt}
                  </p>
                  <span className="mt-3 flex items-center gap-1 text-xs font-semibold text-indigo-500 group-hover:text-indigo-700">
                    Read <ArrowLeft className="w-3 h-3 rotate-180 group-hover:translate-x-0.5 transition-transform" />
                  </span>
                </Link>
              ))}
            </div>
          </div>
        )}

        {/* ── Back to all ─────────────────────────────────── */}
        <div className="mt-8 flex justify-center">
          <Link
            href="/learn"
            className="inline-flex items-center gap-2 text-sm text-gray-500 hover:text-indigo-600 transition-colors"
          >
            <BookOpen className="w-4 h-4" />
            Browse all articles
          </Link>
        </div>
      </div>
    </div>
  );
}
