"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { motion, AnimatePresence, useScroll, useSpring, useTransform } from "framer-motion";
import {
  ArrowLeft, Clock, Calendar, Tag, ChevronRight,
  TrendingUp, Brain, Shield, Code2, AlertTriangle,
  Loader2, MessageCircleQuestion, Check, Copy
} from "lucide-react";
import { Navigation, Footer } from "../../page";

const API = process.env.NEXT_PUBLIC_API_URL ?? "";

// ── Types ─────────────────────────────────────────────────────────────────────
interface FAQItem {
  question: string;
  answer: string;
}

interface BlogPost {
  id: string;
  slug: string;
  title: string;
  excerpt: string;
  content: string;
  author: string;
  author_role: string;
  author_initials: string;
  category: string;
  tags: string[];
  read_time: string;
  published_at: string;
  featured: boolean;
  cover_image: string;
  meta_description: string;
  faq: FAQItem[];
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" });
  } catch { return iso; }
}

function CategoryIcon({ category }: { category: string }) {
  const cls = "h-4 w-4";
  if (category?.includes("AI") || category?.includes("Model")) return <Brain className={cls} />;
  if (category?.includes("Security"))    return <Shield className={cls} />;
  if (category?.includes("Engineering")) return <Code2 className={cls} />;
  return <TrendingUp className={cls} />;
}

// ── Custom Code Block with Copy ───────────────────────────────────────────────
function CodeBlock({ children, inline, className }: any) {
  const [copied, setCopied] = useState(false);
  
  const handleCopy = () => {
    navigator.clipboard.writeText(String(children));
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  if (inline) {
    return <code className="rounded-md bg-primary/10 px-1.5 py-0.5 font-mono text-sm text-primary ring-1 ring-primary/20">{children}</code>;
  }

  return (
    <div className="group relative my-6">
      <div className="absolute right-3 top-3 z-10">
        <button onClick={handleCopy} className="rounded-md bg-white/10 p-1.5 text-zinc-400 hover:bg-white/20 hover:text-white transition-colors backdrop-blur-md">
          {copied ? <Check className="h-4 w-4 text-emerald-400" /> : <Copy className="h-4 w-4" />}
        </button>
      </div>
      <pre className="overflow-x-auto rounded-2xl bg-zinc-950 p-5 shadow-2xl ring-1 ring-white/10">
        <code className="block font-mono text-sm leading-relaxed text-zinc-300">{children}</code>
      </pre>
    </div>
  );
}

// ── Markdown renderer ─────────────────────────────────────────────────────────
function ArticleBody({ content }: { content: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        h1: ({ children }) => <h1 className="mb-6 mt-12 text-4xl font-extrabold tracking-tight text-foreground lg:text-5xl">{children}</h1>,
        h2: ({ children }) => <h2 className="mb-4 mt-12 text-3xl font-bold tracking-tight text-foreground pb-2 border-b border-border/30">{children}</h2>,
        h3: ({ children }) => <h3 className="mb-3 mt-8 text-2xl font-bold text-foreground">{children}</h3>,
        h4: ({ children }) => <h4 className="mb-2 mt-6 text-xl font-semibold text-foreground">{children}</h4>,
        p: ({ children }) => <p className="mb-6 text-lg leading-relaxed text-muted-foreground">{children}</p>,
        ul: ({ children }) => <ul className="mb-6 ml-6 list-none space-y-3 text-lg text-muted-foreground [&>li]:relative [&>li]:before:absolute [&>li]:before:-left-5 [&>li]:before:top-2.5 [&>li]:before:h-1.5 [&>li]:before:w-1.5 [&>li]:before:rounded-full [&>li]:before:bg-primary/60">{children}</ul>,
        ol: ({ children }) => <ol className="mb-6 ml-6 list-decimal space-y-3 text-lg text-muted-foreground">{children}</ol>,
        li: ({ children }) => <li className="leading-relaxed">{children}</li>,
        blockquote: ({ children }) => (
          <blockquote className="relative my-8 overflow-hidden rounded-r-2xl border-l-4 border-primary bg-primary/5 py-4 pl-6 pr-4 font-serif text-xl italic text-foreground shadow-[inset_0_1px_0_rgba(255,255,255,0.1)]">
            <div className="absolute -left-10 -top-10 h-32 w-32 rounded-full bg-primary/10 blur-3xl pointer-events-none" />
            <span className="relative z-10 text-muted-foreground">{children}</span>
          </blockquote>
        ),
        code: CodeBlock,
        pre: ({ children }) => <>{children}</>, // Handled inside CodeBlock
        strong: ({ children }) => <strong className="font-bold text-foreground">{children}</strong>,
        a: ({ href, children }) => (
          <a href={href} target="_blank" rel="noopener noreferrer" className="font-medium text-primary underline decoration-primary/30 decoration-2 underline-offset-4 transition-colors hover:decoration-primary">
            {children}
          </a>
        ),
        table: ({ children }) => (
          <div className="my-8 overflow-x-auto rounded-2xl border border-border/50 bg-card/20 shadow-xl">
            <table className="w-full text-sm">{children}</table>
          </div>
        ),
        thead: ({ children }) => <thead className="bg-muted/50 text-muted-foreground border-b border-border/50">{children}</thead>,
        th: ({ children }) => <th className="px-5 py-4 text-left font-bold uppercase tracking-wider">{children}</th>,
        td: ({ children }) => <td className="border-t border-border/30 px-5 py-4 text-muted-foreground transition-colors hover:bg-muted/20">{children}</td>,
        hr: () => <hr className="my-12 border-border/40" />,
      }}
    >
      {content}
    </ReactMarkdown>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────
export default function ArticlePage() {
  const params = useParams();
  const router = useRouter();
  const slug   = params?.slug as string;

  const [post, setPost]       = useState<BlogPost | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState<string | null>(null);
  const [openFaq, setOpenFaq] = useState<number | null>(null);

  // Scroll animations
  const { scrollYProgress } = useScroll();
  const scaleX = useSpring(scrollYProgress, { stiffness: 100, damping: 30, restDelta: 0.001 });
  const opacityHeader = useTransform(scrollYProgress, [0, 0.2], [1, 0]);
  const yHeader = useTransform(scrollYProgress, [0, 0.2], [0, 50]);

  useEffect(() => {
    if (!slug) return;
    setLoading(true);
    setError(null);
    fetch(`${API}/api/blogs/${encodeURIComponent(slug)}`)
      .then(async (r) => {
        if (r.status === 404) throw new Error("Article not found.");
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((data) => setPost(data))
      .catch((e) => setError(e.message ?? "Could not load article."))
      .finally(() => setLoading(false));
  }, [slug]);

  if (loading) {
    return (
      <main className="min-h-screen bg-background text-foreground">
        <Navigation />
        <div className="flex min-h-[70vh] items-center justify-center">
          <div className="flex flex-col items-center gap-4 text-muted-foreground">
            <Loader2 className="h-10 w-10 animate-spin text-primary" />
            <p className="font-medium tracking-wide">Decoding intelligence…</p>
          </div>
        </div>
        <Footer />
      </main>
    );
  }

  if (error || !post) {
    return (
      <main className="min-h-screen bg-background text-foreground">
        <Navigation />
        <div className="mx-auto max-w-2xl px-6 py-32 text-center">
          <motion.div initial={{ scale: 0.8, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} className="mb-6 flex h-20 w-20 mx-auto items-center justify-center rounded-3xl bg-red-500/10 shadow-[0_0_30px_rgba(239,68,68,0.2)]">
            <AlertTriangle className="h-10 w-10 text-red-500" />
          </motion.div>
          <h1 className="mb-4 text-3xl font-bold">{error ?? "Article not found"}</h1>
          <p className="mb-8 text-lg text-muted-foreground">
            The data you are attempting to access has moved or does not exist in our current index.
          </p>
          <Link href="/blog" className="inline-flex items-center gap-2 rounded-2xl bg-primary px-8 py-3.5 text-sm font-bold text-primary-foreground transition-transform hover:scale-105 shadow-xl">
            <ArrowLeft className="h-4 w-4" /> Return to Intelligence Base
          </Link>
        </div>
        <Footer />
      </main>
    );
  }

  return (
    <main className="relative min-h-screen bg-background text-foreground selection:bg-primary/30">
      <Navigation />

      {/* Floating Progress Bar */}
      <motion.div 
        className="fixed top-0 left-0 right-0 h-1.5 bg-primary origin-left z-50 shadow-[0_0_10px_rgba(var(--primary-rgb),0.5)]"
        style={{ scaleX }}
      />

      {/* ── Immersive Hero ── */}
      <motion.section style={{ opacity: opacityHeader, y: yHeader }} className="mx-auto max-w-4xl px-6 pb-12 pt-36">
        
        {/* Breadcrumb */}
        <motion.nav initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} className="mb-10 flex items-center gap-2 text-xs font-medium text-muted-foreground uppercase tracking-widest">
          <Link href="/" className="hover:text-primary transition-colors">Home</Link>
          <ChevronRight className="h-3.5 w-3.5 opacity-50" />
          <Link href="/blog" className="hover:text-primary transition-colors">Intelligence</Link>
          <ChevronRight className="h-3.5 w-3.5 opacity-50" />
          <span className="text-primary truncate max-w-[200px]">{post.category}</span>
        </motion.nav>

        {/* Title */}
        <motion.h1 
          initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.1, duration: 0.8, ease: "easeOut" }}
          className="mb-8 text-4xl font-extrabold leading-[1.1] tracking-tight sm:text-6xl"
        >
          {post.title}
        </motion.h1>

        {/* Excerpt */}
        {post.excerpt && (
          <motion.p initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.2 }} className="mb-10 text-xl leading-relaxed text-muted-foreground sm:text-2xl font-light">
            {post.excerpt}
          </motion.p>
        )}

        {/* Meta / Author Row */}
        <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.3 }} className="flex flex-wrap items-center justify-between gap-6 border-y border-border/30 py-6">
          <div className="flex items-center gap-4">
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-primary/10 text-sm font-bold text-primary ring-1 ring-primary/20 shadow-inner">
              {post.author_initials || post.author.split(" ").map(n => n[0]).join("").slice(0, 2)}
            </div>
            <div>
              <p className="text-base font-bold">{post.author}</p>
              <p className="text-xs text-primary font-medium uppercase tracking-wider">{post.author_role}</p>
            </div>
          </div>
          
          <div className="flex flex-wrap items-center gap-4">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-muted/40 px-3 py-1.5 text-xs font-medium text-muted-foreground backdrop-blur-md">
              <Calendar className="h-3.5 w-3.5" />
              {formatDate(post.published_at)}
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-primary/10 px-3 py-1.5 text-xs font-bold text-primary ring-1 ring-primary/20 backdrop-blur-md">
              <Clock className="h-3.5 w-3.5" />
              {post.read_time} read
            </span>
          </div>
        </motion.div>
      </motion.section>

      {/* ── Parallax Cover Image ── */}
      {post.cover_image && (
        <section className="mx-auto max-w-5xl px-6 pb-16">
          <motion.div 
            initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} transition={{ delay: 0.4, duration: 0.8 }}
            className="overflow-hidden rounded-[2.5rem] bg-muted/20 shadow-2xl ring-1 ring-white/10"
          >
            <img src={post.cover_image} alt={post.title} className="h-96 w-full object-cover sm:h-[500px]" onError={(e) => { (e.target as HTMLImageElement).style.display = "none"; }} />
          </motion.div>
        </section>
      )}

      {/* ── Article body ── */}
      <motion.section initial={{ opacity: 0, y: 30 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.5, duration: 0.8 }} className="mx-auto max-w-3xl px-6 pb-20">
        <div className="prose-custom">
          <ArticleBody content={post.content} />
        </div>
      </motion.section>

      {/* ── FAQ ── */}
      {post.faq && post.faq.length > 0 && (
        <section className="mx-auto max-w-3xl px-6 pb-20">
          <div className="relative overflow-hidden rounded-3xl border border-white/5 bg-card/40 p-8 sm:p-12 backdrop-blur-xl shadow-2xl">
            <div className="absolute -top-24 -right-24 h-48 w-48 rounded-full bg-primary/20 blur-[80px] pointer-events-none" />
            
            <div className="mb-8 flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10 text-primary ring-1 ring-primary/20">
                <MessageCircleQuestion className="h-5 w-5" />
              </div>
              <h2 className="text-2xl font-bold">Frequently Asked Questions</h2>
            </div>
            
            <div className="space-y-4">
              {post.faq.map((item, i) => (
                <div key={i} className={`rounded-2xl border transition-colors duration-300 ${openFaq === i ? "border-primary/40 bg-primary/5" : "border-border/40 hover:border-border"}`}>
                  <button onClick={() => setOpenFaq(openFaq === i ? null : i)} className="flex w-full items-center justify-between px-6 py-5 text-left font-semibold outline-none">
                    <span className="text-base">{item.question}</span>
                    <motion.span animate={{ rotate: openFaq === i ? 180 : 0 }} className={`ml-4 flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${openFaq === i ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground"}`}>
                      ▼
                    </motion.span>
                  </button>
                  <AnimatePresence>
                    {openFaq === i && (
                      <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
                        <div className="border-t border-primary/10 px-6 pb-6 pt-4 text-muted-foreground leading-relaxed">
                          {item.answer}
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      {/* ── Tags footer ── */}
      {post.tags.length > 0 && (
        <section className="mx-auto max-w-3xl px-6 pb-20">
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-xs font-bold uppercase tracking-wider text-muted-foreground">Index Tags:</span>
            {post.tags.map(t => (
              <Link key={t} href={`/blog?tag=${encodeURIComponent(t)}`} className="inline-flex items-center gap-1.5 rounded-full border border-border/50 bg-muted/20 px-4 py-1.5 text-xs font-medium text-muted-foreground transition-all hover:border-primary/50 hover:bg-primary/10 hover:text-primary">
                <Tag className="h-3 w-3" />{t}
              </Link>
            ))}
          </div>
        </section>
      )}

      <Footer />
    </main>
  );
}
