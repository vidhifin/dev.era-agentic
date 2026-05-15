'use client';

// ============================================================
// /learn — Article Card Grid
// FinRptAnalyser Knowledge Hub
// ============================================================
import { useState, useEffect } from 'react';
import Link from 'next/link';
import { Navbar } from '@/components/Navbar';
import { Clock, ArrowRight, BookOpen, Sparkles } from 'lucide-react';

type Article = {
  id: string;
  slug: string;
  title: string;
  subtitle: string | null;
  category: string;
  read_time_mins: number;
  excerpt: string;
  featured_quote: string | null;
  featured_quote_author: string | null;
  tags: string[];
  published_at: string;
};

// ── Category styling map ──────────────────────────────────────
const CAT: Record<string, { label: string; text: string; bg: string; border: string; dot: string }> = {
  'financial-statements': {
    label:  'Financial Statements',
    text:   'text-indigo-700',
    bg:     'bg-indigo-50',
    border: 'border-indigo-100',
    dot:    'bg-indigo-500',
  },
  'valuation': {
    label:  'Valuation',
    text:   'text-violet-700',
    bg:     'bg-violet-50',
    border: 'border-violet-100',
    dot:    'bg-violet-500',
  },
  'investment-philosophy': {
    label:  'Investment Philosophy',
    text:   'text-emerald-700',
    bg:     'bg-emerald-50',
    border: 'border-emerald-100',
    dot:    'bg-emerald-500',
  },
  'equity-research': {
    label:  'Equity Research',
    text:   'text-orange-700',
    bg:     'bg-orange-50',
    border: 'border-orange-100',
    dot:    'bg-orange-500',
  },
  'market-concepts': {
    label:  'Market Concepts',
    text:   'text-gray-700',
    bg:     'bg-gray-100',
    border: 'border-gray-200',
    dot:    'bg-gray-400',
  },
};

function SkeletonCard() {
  return (
    <div className="bg-white rounded-xl border border-[#e1e4e8] p-6 animate-pulse">
      <div className="flex items-center justify-between mb-4">
        <div className="h-5 bg-gray-200 rounded-full w-32" />
        <div className="h-4 bg-gray-100 rounded w-16" />
      </div>
      <div className="h-5 bg-gray-200 rounded w-full mb-1.5" />
      <div className="h-5 bg-gray-200 rounded w-4/5 mb-4" />
      <div className="h-3.5 bg-gray-100 rounded w-full mb-1" />
      <div className="h-3.5 bg-gray-100 rounded w-5/6 mb-1" />
      <div className="h-3.5 bg-gray-100 rounded w-3/4 mb-6" />
      <div className="flex items-center justify-between pt-4 border-t border-gray-100">
        <div className="flex gap-1.5">
          <div className="h-5 bg-gray-100 rounded-full w-16" />
          <div className="h-5 bg-gray-100 rounded-full w-20" />
        </div>
        <div className="h-4 bg-gray-200 rounded w-14" />
      </div>
    </div>
  );
}

export default function LearnPage() {
  const [articles,       setArticles]       = useState<Article[]>([]);
  const [loading,        setLoading]        = useState(true);
  const [activeCategory, setActiveCategory] = useState('all');

  useEffect(() => {
    fetch('/api/learn/articles')
      .then(r => r.json())
      .then(data => { setArticles(data.articles ?? []); setLoading(false); })
      .catch(() => setLoading(false));
  }, []);

  const categoriesInUse = ['all', ...Array.from(new Set(articles.map(a => a.category)))];

  const filtered =
    activeCategory === 'all'
      ? articles
      : articles.filter(a => a.category === activeCategory);

  return (
    <div className="min-h-screen bg-[#f5f6f8]">
      <Navbar />

      {/* ── Hero ─────────────────────────────────────────────── */}
      <div className="bg-white border-b border-[#e1e4e8]">
        <div className="mx-auto max-w-7xl px-4 pt-10 pb-8">
          <div className="max-w-2xl">
            <div className="inline-flex items-center gap-2 bg-indigo-50 text-indigo-700 text-xs font-semibold px-3 py-1.5 rounded-full mb-4 border border-indigo-100">
              <Sparkles className="w-3.5 h-3.5" />
              Knowledge Base
            </div>
            <h1 className="text-3xl font-bold text-[#1a1f36] mb-3 leading-tight">
              Equity Research, Explained
            </h1>
            <p className="text-gray-500 text-base leading-relaxed">
              Short, precise articles on financial statements, valuation, and the principles of disciplined investing — written for serious investors who want clarity without jargon.
            </p>
          </div>
        </div>

        {/* Category filter bar — inside the white header */}
        <div className="mx-auto max-w-7xl px-4 pb-3 flex items-center gap-2 overflow-x-auto">
          {categoriesInUse.map(cat => {
            const config  = cat === 'all' ? null : CAT[cat];
            const isActive = activeCategory === cat;
            return (
              <button
                key={cat}
                onClick={() => setActiveCategory(cat)}
                className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-semibold whitespace-nowrap transition-all border ${
                  isActive
                    ? cat === 'all'
                      ? 'bg-[#1a1f36] text-white border-[#1a1f36]'
                      : `${config?.bg} ${config?.text} ${config?.border}`
                    : 'bg-transparent text-gray-500 border-gray-200 hover:border-gray-300 hover:text-gray-700'
                }`}
              >
                {config && (
                  <span className={`w-1.5 h-1.5 rounded-full ${config.dot}`} />
                )}
                {cat === 'all' ? 'All Articles' : (config?.label ?? cat)}
              </button>
            );
          })}
        </div>
      </div>

      {/* ── Article Grid ─────────────────────────────────────── */}
      <div className="mx-auto max-w-7xl px-4 py-8">
        {loading ? (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {[...Array(5)].map((_, i) => <SkeletonCard key={i} />)}
          </div>
        ) : filtered.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-24 text-gray-400">
            <BookOpen className="w-10 h-10 mb-3 opacity-30" />
            <p className="text-base font-medium text-gray-500">No articles yet in this category</p>
            <p className="text-sm mt-1">New articles are published regularly — check back soon.</p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {filtered.map(article => {
              const config = CAT[article.category];
              return (
                <Link
                  key={article.slug}
                  href={`/learn/${article.slug}`}
                  className="group bg-white rounded-xl border border-[#e1e4e8] p-6 hover:shadow-md hover:border-indigo-200 transition-all duration-200 flex flex-col"
                >
                  {/* Header row */}
                  <div className="flex items-center justify-between mb-4">
                    <span
                      className={`inline-flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full border
                        ${config?.bg ?? 'bg-gray-100'}
                        ${config?.text ?? 'text-gray-700'}
                        ${config?.border ?? 'border-gray-200'}`}
                    >
                      {config && <span className={`w-1.5 h-1.5 rounded-full ${config.dot}`} />}
                      {config?.label ?? article.category}
                    </span>
                    <span className="flex items-center gap-1 text-xs text-gray-400">
                      <Clock className="w-3 h-3" />
                      {article.read_time_mins} min
                    </span>
                  </div>

                  {/* Title */}
                  <h2 className="text-[0.95rem] font-bold text-[#1a1f36] mb-2 leading-snug group-hover:text-indigo-700 transition-colors">
                    {article.title}
                  </h2>

                  {/* Subtitle */}
                  {article.subtitle && (
                    <p className="text-xs text-gray-400 mb-3 leading-relaxed italic">
                      {article.subtitle}
                    </p>
                  )}

                  {/* Excerpt */}
                  <p className="text-sm text-gray-600 leading-relaxed flex-1 line-clamp-3">
                    {article.excerpt}
                  </p>

                  {/* Quote teaser */}
                  {article.featured_quote && article.featured_quote_author && (
                    <div className="mt-3 px-3 py-2 bg-gray-50 rounded-lg border border-gray-100">
                      <p className="text-xs text-gray-500 italic line-clamp-1">
                        "{article.featured_quote}"
                      </p>
                      <p className="text-xs text-gray-400 mt-0.5 font-medium">
                        — {article.featured_quote_author}
                      </p>
                    </div>
                  )}

                  {/* Footer */}
                  <div className="mt-4 flex items-center justify-between pt-4 border-t border-gray-100">
                    <div className="flex flex-wrap gap-1.5">
                      {article.tags.slice(0, 2).map(tag => (
                        <span key={tag} className="text-xs text-gray-400 bg-gray-50 px-2 py-0.5 rounded-full border border-gray-100">
                          {tag}
                        </span>
                      ))}
                    </div>
                    <span className="flex items-center gap-1 text-xs font-semibold text-indigo-500 group-hover:text-indigo-700 transition-colors">
                      Read <ArrowRight className="w-3 h-3 group-hover:translate-x-0.5 transition-transform" />
                    </span>
                  </div>
                </Link>
              );
            })}
          </div>
        )}

        {/* Article count */}
        {!loading && filtered.length > 0 && (
          <p className="text-center text-xs text-gray-400 mt-8">
            {filtered.length} article{filtered.length !== 1 ? 's' : ''}
            {activeCategory !== 'all' ? ` in ${CAT[activeCategory]?.label ?? activeCategory}` : ' total'}
          </p>
        )}
      </div>
    </div>
  );
}
