"use client";

import { useMemo, useState } from "react";
import { GraduationCap, FileText, Clock, ArrowLeft, Quote } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { LEARN_ARTICLES, LEARN_CAT, type LearnArticle } from "@/lib/learn-articles";

// Synthetic publish dates: newest article = today, each prior one a week earlier.
// Stable per article (keyed on position in LEARN_ARTICLES), shown ordered by recency.
function articleDate(slug: string): Date {
  const i = LEARN_ARTICLES.findIndex((a) => a.slug === slug);
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - (i < 0 ? 0 : i) * 7);
  return d;
}
const fmtArticleDate = (d: Date) =>
  d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

const FAQS: { q: string; a: string }[] = [
  {
    q: "What tickers does Intrynsic support?",
    a: "Intrynsic covers NSE/BSE-listed Indian equities. Enter the NSE/BSE symbol (for example RELIANCE, HDFCBANK or TCS) in any analysis tool.",
  },
  {
    q: "How accurate is the intrinsic value?",
    a: "Intrinsic value is an estimate built on assumptions about growth, discount rates and terminal value. Treat the output as a range and a starting point for your own research, not a guarantee.",
  },
  {
    q: "Where does the data come from?",
    a: "Fundamentals are sourced from public filings and market data providers. Promise Scores are derived from annual reports and earnings-call transcripts that have been indexed in Intrynsic.",
  },
  {
    q: "Is this investment advice?",
    a: "No. Intrynsic is an analytics and research tool. Nothing here is a recommendation to buy or sell any security. Always do your own diligence or consult a registered advisor.",
  },
];

// Prose styling for the trusted article HTML, via Tailwind arbitrary selectors.
const PROSE = cn(
  "max-w-none text-[15px] leading-relaxed text-muted-foreground",
  "[&_h2]:text-foreground [&_h2]:text-xl [&_h2]:font-bold [&_h2]:mt-8 [&_h2]:mb-3",
  "[&_h3]:text-foreground [&_h3]:text-base [&_h3]:font-semibold [&_h3]:mt-6 [&_h3]:mb-2",
  "[&_p]:mb-4 [&_strong]:text-foreground [&_strong]:font-semibold",
  "[&_ul]:list-disc [&_ul]:pl-6 [&_ul]:mb-4 [&_ul]:space-y-1.5",
  "[&_ol]:list-decimal [&_ol]:pl-6 [&_ol]:mb-4 [&_ol]:space-y-1.5",
  "[&_li]:marker:text-primary/60",
  "[&_a]:text-primary [&_a]:underline [&_a]:underline-offset-2"
);

function catLabel(c: string) {
  return LEARN_CAT[c]?.label || c;
}

export function LearningView() {
  const [activeCat, setActiveCat] = useState<string>("all");
  const [openSlug, setOpenSlug] = useState<string | null>(null);

  const article = useMemo(
    () => LEARN_ARTICLES.find((a) => a.slug === openSlug) || null,
    [openSlug]
  );

  const cats = useMemo(() => {
    const inUse = new Set(LEARN_ARTICLES.map((a) => a.category));
    return ["all", ...Object.keys(LEARN_CAT).filter((c) => inUse.has(c))];
  }, []);

  const visible = useMemo(
    () =>
      activeCat === "all"
        ? LEARN_ARTICLES
        : LEARN_ARTICLES.filter((a) => a.category === activeCat),
    [activeCat]
  );

  // ── Article reader ──
  if (article) {
    return <ArticleReader article={article} onBack={() => setOpenSlug(null)} />;
  }

  // ── Grid ──
  return (
    <div className="space-y-6 animate-fade-in">
      {/* Category filter */}
      <div className="flex flex-wrap gap-2">
        {cats.map((c) => (
          <button
            key={c}
            onClick={() => setActiveCat(c)}
            className={cn(
              "rounded-full px-3.5 py-1.5 text-xs font-medium transition-colors border",
              activeCat === c
                ? "bg-primary text-primary-foreground border-primary"
                : "border-border/60 text-muted-foreground hover:text-foreground hover:border-primary/40"
            )}
          >
            {c === "all" ? "All Articles" : catLabel(c)}
          </button>
        ))}
      </div>

      {/* Article cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {visible.map((a) => (
          <button
            key={a.slug}
            onClick={() => {
              setOpenSlug(a.slug);
              if (typeof window !== "undefined") window.scrollTo({ top: 0 });
            }}
            className="glass-card border border-border/50 rounded-xl p-5 text-left transition-all hover:border-primary/40 hover:-translate-y-0.5 flex flex-col"
          >
            <div className="flex items-center justify-between gap-2 mb-3">
              <span className="text-[10px] uppercase tracking-wider font-semibold text-primary bg-primary/10 rounded px-2 py-0.5">
                {catLabel(a.category)}
              </span>
              <span className="text-[11px] text-muted-foreground flex items-center gap-2">
                <span>{fmtArticleDate(articleDate(a.slug))}</span>
                <span className="flex items-center gap-1"><Clock className="h-3 w-3" /> {a.readTime} min</span>
              </span>
            </div>
            <h3 className="font-semibold text-base leading-snug">{a.title}</h3>
            <p className="text-sm text-muted-foreground mt-2 line-clamp-3 flex-1">{a.excerpt}</p>
            {a.tags && a.tags.length > 0 && (
              <div className="flex flex-wrap gap-1 mt-3">
                {a.tags.slice(0, 3).map((t) => (
                  <span key={t} className="text-[10px] bg-secondary/50 border border-border/40 rounded px-1.5 py-0.5 text-muted-foreground">
                    {t}
                  </span>
                ))}
              </div>
            )}
          </button>
        ))}
      </div>

      {/* FAQ */}
      <div className="space-y-4">
        <h2 className="text-lg font-semibold flex items-center gap-2">
          <FileText className="h-5 w-5 text-primary" />
          Frequently Asked Questions
        </h2>
        <div className="glass-card rounded-xl px-6 py-2">
          <Accordion type="single" collapsible className="w-full">
            {FAQS.map((faq, i) => (
              <AccordionItem key={i} value={`faq-${i}`}>
                <AccordionTrigger>{faq.q}</AccordionTrigger>
                <AccordionContent className="text-muted-foreground">{faq.a}</AccordionContent>
              </AccordionItem>
            ))}
          </Accordion>
        </div>
      </div>
    </div>
  );
}

function ArticleReader({ article, onBack }: { article: LearnArticle; onBack: () => void }) {
  return (
    <div className="space-y-6 animate-fade-in max-w-3xl mx-auto">
      <button
        onClick={onBack}
        className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors"
      >
        <ArrowLeft className="h-4 w-4" /> Back to all articles
      </button>

      <header className="space-y-3">
        <span className="text-[10px] uppercase tracking-wider font-semibold text-primary bg-primary/10 rounded px-2 py-0.5">
          {catLabel(article.category)}
        </span>
        <h1 className="text-3xl font-bold leading-tight">{article.title}</h1>
        <p className="text-lg text-muted-foreground">{article.subtitle}</p>
        <div className="flex items-center gap-3 text-xs text-muted-foreground">
          <span>{fmtArticleDate(articleDate(article.slug))}</span>
          <span className="opacity-40">·</span>
          <span className="flex items-center gap-1">
            <Clock className="h-3.5 w-3.5" /> {article.readTime} min read
          </span>
        </div>
      </header>

      {article.quote && (
        <blockquote className="glass-card rounded-xl p-5 border-l-4 border-primary/60">
          <Quote className="h-5 w-5 text-primary/50 mb-2" />
          <p className="text-base italic text-foreground">{article.quote}</p>
          {(article.quoteAuthor || article.quoteSource) && (
            <footer className="text-xs text-muted-foreground mt-2">
              — {article.quoteAuthor}
              {article.quoteSource ? `, ${article.quoteSource}` : ""}
            </footer>
          )}
        </blockquote>
      )}

      {/* Trusted, self-authored HTML */}
      <article className={PROSE} dangerouslySetInnerHTML={{ __html: article.content }} />

      {article.tags && article.tags.length > 0 && (
        <div className="flex flex-wrap gap-1.5 border-t border-border/40 pt-5">
          {article.tags.map((t) => (
            <span key={t} className="text-[11px] bg-secondary/50 border border-border/40 rounded px-2 py-0.5 text-muted-foreground">
              {t}
            </span>
          ))}
        </div>
      )}

      <button
        onClick={onBack}
        className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors"
      >
        <ArrowLeft className="h-4 w-4" /> Back to all articles
      </button>
    </div>
  );
}
