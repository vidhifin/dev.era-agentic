"use client";

import { useState, useEffect, useMemo } from "react";
import Link from "next/link";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  motion,
  AnimatePresence,
  useScroll,
  useSpring,
  useTransform,
} from "framer-motion";
import {
  ArrowLeft,
  Clock,
  Calendar,
  Tag,
  ChevronRight,
  TrendingUp,
  Brain,
  Shield,
  Code2,
  Check,
  Copy,
  MessageCircleQuestion,
  List,
  Link2,
  Twitter,
  Linkedin,
} from "lucide-react";
import { Navigation, Footer } from "../../page";

// ── Types ─────────────────────────────────────────────────────────────────────
export interface FAQItem {
  question: string;
  answer: string;
}

export interface BlogPost {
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

interface TOCItem {
  level: number;
  text: string;
  id: string;
}

// ── Helpers ───────────────────────────────────────────────────────────────────
function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString("en-IN", {
      day: "numeric",
      month: "long",
      year: "numeric",
    });
  } catch {
    return iso;
  }
}

function slugify(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
}

function getTextContent(node: React.ReactNode): string {
  if (typeof node === "string") return node;
  if (typeof node === "number") return String(node);
  if (!node) return "";
  if (Array.isArray(node)) return node.map(getTextContent).join("");
  if (typeof node === "object" && "props" in (node as object)) {
    return getTextContent((node as { props?: { children?: React.ReactNode } }).props?.children);
  }
  return "";
}

function extractTOC(content: string): TOCItem[] {
  const items: TOCItem[] = [];
  for (const line of content.split("\n")) {
    const m = line.match(/^(#{2,3})\s+(.+)$/);
    if (m) {
      const text = m[2]
        .replace(/\*\*/g, "")
        .replace(/`/g, "")
        .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
        .trim();
      items.push({ level: m[1].length, text, id: slugify(text) });
    }
  }
  return items;
}

// ── Category Icon ─────────────────────────────────────────────────────────────
function CategoryIcon({ category }: { category: string }) {
  const cls = "h-4 w-4";
  if (category?.includes("AI") || category?.includes("Model"))
    return <Brain className={cls} />;
  if (category?.includes("Security")) return <Shield className={cls} />;
  if (category?.includes("Engineering")) return <Code2 className={cls} />;
  return <TrendingUp className={cls} />;
}

// ── TOC Sidebar ───────────────────────────────────────────────────────────────
function TOCSidebar({
  items,
  activeId,
}: {
  items: TOCItem[];
  activeId: string;
}) {
  if (!items.length) return null;
  return (
    <nav className="hidden lg:block">
      <div className="sticky top-32 max-h-[calc(100vh-10rem)] overflow-y-auto scrollbar-thin">
        <div className="rounded-2xl border border-border/30 bg-card/30 p-5 backdrop-blur-xl shadow-xl">
          <div className="mb-4 flex items-center gap-2">
            <List className="h-4 w-4 text-primary" />
            <span className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
              Contents
            </span>
          </div>
          <ul className="space-y-0.5">
            {items.map((item) => (
              <li
                key={item.id}
                style={{ paddingLeft: item.level === 3 ? "0.75rem" : "0" }}
              >
                <a
                  href={`#${item.id}`}
                  onClick={(e) => {
                    e.preventDefault();
                    document
                      .getElementById(item.id)
                      ?.scrollIntoView({ behavior: "smooth", block: "start" });
                  }}
                  className={`flex items-start gap-1.5 rounded-lg px-3 py-1.5 text-xs leading-snug transition-all duration-200 ${
                    activeId === item.id
                      ? "bg-primary/10 font-semibold text-primary"
                      : "text-muted-foreground hover:bg-muted/30 hover:text-foreground"
                  }`}
                >
                  {item.level === 3 && (
                    <span className="mt-0.5 shrink-0 text-[8px] text-primary/40">
                      ↳
                    </span>
                  )}
                  {item.text}
                </a>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </nav>
  );
}

// ── Social Share ──────────────────────────────────────────────────────────────
function SocialShare({ title }: { title: string }) {
  const [copied, setCopied] = useState(false);
  const [url, setUrl] = useState("");

  useEffect(() => {
    setUrl(window.location.href);
  }, []);

  const handleCopy = () => {
    navigator.clipboard.writeText(url);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const text = encodeURIComponent(`${title} — via ERA Finance`);
  const enc  = encodeURIComponent(url);

  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="mr-1 text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
        Share:
      </span>
      <a
        href={`https://twitter.com/intent/tweet?text=${text}&url=${enc}`}
        target="_blank"
        rel="noopener noreferrer"
        className="flex h-9 w-9 items-center justify-center rounded-full border border-border/50 bg-muted/20 text-muted-foreground transition-all hover:border-sky-500/50 hover:bg-sky-500/10 hover:text-sky-400"
        aria-label="Share on Twitter"
      >
        <Twitter className="h-3.5 w-3.5" />
      </a>
      <a
        href={`https://www.linkedin.com/sharing/share-offsite/?url=${enc}`}
        target="_blank"
        rel="noopener noreferrer"
        className="flex h-9 w-9 items-center justify-center rounded-full border border-border/50 bg-muted/20 text-muted-foreground transition-all hover:border-blue-500/50 hover:bg-blue-500/10 hover:text-blue-400"
        aria-label="Share on LinkedIn"
      >
        <Linkedin className="h-3.5 w-3.5" />
      </a>
      {/* WhatsApp */}
      <a
        href={`https://wa.me/?text=${text}%20${enc}`}
        target="_blank"
        rel="noopener noreferrer"
        className="flex h-9 w-9 items-center justify-center rounded-full border border-border/50 bg-muted/20 text-muted-foreground transition-all hover:border-emerald-500/50 hover:bg-emerald-500/10 hover:text-emerald-400"
        aria-label="Share on WhatsApp"
      >
        <svg className="h-3.5 w-3.5" viewBox="0 0 24 24" fill="currentColor">
          <path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413z" />
        </svg>
      </a>
      <button
        onClick={handleCopy}
        className="flex h-9 items-center gap-1.5 rounded-full border border-border/50 bg-muted/20 px-3 text-xs font-medium text-muted-foreground transition-all hover:border-primary/50 hover:bg-primary/10 hover:text-primary"
      >
        {copied ? (
          <>
            <Check className="h-3.5 w-3.5 text-emerald-400" /> Copied!
          </>
        ) : (
          <>
            <Link2 className="h-3.5 w-3.5" /> Copy link
          </>
        )}
      </button>
    </div>
  );
}

// ── Code Block with Copy ──────────────────────────────────────────────────────
function CodeBlock({ children, inline, className: _cls }: {
  children?: React.ReactNode;
  inline?: boolean;
  className?: string;
}) {
  const [copied, setCopied] = useState(false);
  const code = String(children ?? "");

  if (inline) {
    return (
      <code className="rounded-md bg-primary/10 px-1.5 py-0.5 font-mono text-sm text-primary ring-1 ring-primary/20">
        {children}
      </code>
    );
  }

  return (
    <div className="group relative my-6">
      <div className="absolute right-3 top-3 z-10">
        <button
          onClick={() => {
            navigator.clipboard.writeText(code);
            setCopied(true);
            setTimeout(() => setCopied(false), 2000);
          }}
          className="rounded-md bg-white/10 p-1.5 text-zinc-400 hover:bg-white/20 hover:text-white transition-colors backdrop-blur-md"
        >
          {copied ? (
            <Check className="h-4 w-4 text-emerald-400" />
          ) : (
            <Copy className="h-4 w-4" />
          )}
        </button>
      </div>
      <pre className="overflow-x-auto rounded-2xl bg-zinc-950 p-5 shadow-2xl ring-1 ring-white/10">
        <code className="block font-mono text-sm leading-relaxed text-zinc-300">
          {children}
        </code>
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
        h1: ({ children }) => (
          <h1 className="mb-6 mt-12 text-4xl font-extrabold tracking-tight text-foreground lg:text-5xl">
            {children}
          </h1>
        ),
        h2: ({ children }) => {
          const id = slugify(getTextContent(children));
          return (
            <h2
              id={id}
              className="mb-4 mt-12 scroll-mt-28 text-3xl font-bold tracking-tight text-foreground pb-2 border-b border-border/30"
            >
              {children}
            </h2>
          );
        },
        h3: ({ children }) => {
          const id = slugify(getTextContent(children));
          return (
            <h3
              id={id}
              className="mb-3 mt-8 scroll-mt-28 text-2xl font-bold text-foreground"
            >
              {children}
            </h3>
          );
        },
        h4: ({ children }) => (
          <h4 className="mb-2 mt-6 text-xl font-semibold text-foreground">
            {children}
          </h4>
        ),
        p: ({ children }) => (
          <p className="mb-6 text-lg leading-relaxed text-muted-foreground">
            {children}
          </p>
        ),
        ul: ({ children }) => (
          <ul className="mb-6 ml-6 list-none space-y-3 text-lg text-muted-foreground [&>li]:relative [&>li]:before:absolute [&>li]:before:-left-5 [&>li]:before:top-2.5 [&>li]:before:h-1.5 [&>li]:before:w-1.5 [&>li]:before:rounded-full [&>li]:before:bg-primary/60">
            {children}
          </ul>
        ),
        ol: ({ children }) => (
          <ol className="mb-6 ml-6 list-decimal space-y-3 text-lg text-muted-foreground">
            {children}
          </ol>
        ),
        li: ({ children }) => (
          <li className="leading-relaxed">{children}</li>
        ),
        blockquote: ({ children }) => (
          <blockquote className="relative my-8 overflow-hidden rounded-r-2xl border-l-4 border-primary bg-primary/5 py-4 pl-6 pr-4 font-serif text-xl italic text-foreground shadow-[inset_0_1px_0_rgba(255,255,255,0.1)]">
            <div className="absolute -left-10 -top-10 h-32 w-32 rounded-full bg-primary/10 blur-3xl pointer-events-none" />
            <span className="relative z-10 text-muted-foreground">
              {children}
            </span>
          </blockquote>
        ),
        code: CodeBlock as React.ComponentType<React.HTMLAttributes<HTMLElement>>,
        pre: ({ children }) => <>{children}</>,
        strong: ({ children }) => (
          <strong className="font-bold text-foreground">{children}</strong>
        ),
        a: ({ href, children }) => (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-primary underline decoration-primary/30 decoration-2 underline-offset-4 transition-colors hover:decoration-primary"
          >
            {children}
          </a>
        ),
        table: ({ children }) => (
          <div className="my-8 overflow-x-auto rounded-2xl border border-border/50 bg-card/20 shadow-xl">
            <table className="w-full text-sm">{children}</table>
          </div>
        ),
        thead: ({ children }) => (
          <thead className="bg-muted/50 text-muted-foreground border-b border-border/50">
            {children}
          </thead>
        ),
        th: ({ children }) => (
          <th className="px-5 py-4 text-left font-bold uppercase tracking-wider">
            {children}
          </th>
        ),
        td: ({ children }) => (
          <td className="border-t border-border/30 px-5 py-4 text-muted-foreground transition-colors hover:bg-muted/20">
            {children}
          </td>
        ),
        hr: () => <hr className="my-12 border-border/40" />,
      }}
    >
      {content}
    </ReactMarkdown>
  );
}

// ── Main Client Component ─────────────────────────────────────────────────────
export default function ArticleClient({ post }: { post: BlogPost }) {
  const [openFaq, setOpenFaq] = useState<number | null>(null);
  const [activeId, setActiveId]   = useState("");

  const { scrollYProgress } = useScroll();
  const scaleX        = useSpring(scrollYProgress, { stiffness: 100, damping: 30, restDelta: 0.001 });
  const opacityHeader = useTransform(scrollYProgress, [0, 0.25], [1, 0]);
  const yHeader       = useTransform(scrollYProgress, [0, 0.25], [0, 60]);

  const toc = useMemo(() => extractTOC(post.content), [post.content]);

  // Highlight active TOC section while scrolling
  useEffect(() => {
    if (!toc.length) return;
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) setActiveId(entry.target.id);
        }
      },
      { rootMargin: "-15% 0px -70% 0px" }
    );
    toc.forEach(({ id }) => {
      const el = document.getElementById(id);
      if (el) observer.observe(el);
    });
    return () => observer.disconnect();
  }, [toc]);

  const initials =
    post.author_initials ||
    post.author
      .split(" ")
      .map((n) => n[0])
      .join("")
      .slice(0, 2);

  return (
    <main className="relative min-h-screen bg-background text-foreground selection:bg-primary/30">
      <Navigation />

      {/* Reading Progress Bar */}
      <motion.div
        className="fixed top-0 left-0 right-0 z-50 h-1 bg-primary origin-left shadow-[0_0_12px_rgba(16,185,129,0.6)]"
        style={{ scaleX }}
      />

      {/* ── Hero ── */}
      <motion.section
        style={{ opacity: opacityHeader, y: yHeader }}
        className="mx-auto max-w-4xl px-6 pb-12 pt-36"
      >
        {/* Breadcrumb */}
        <motion.nav
          initial={{ opacity: 0, y: -10 }}
          animate={{ opacity: 1, y: 0 }}
          className="mb-10 flex items-center gap-2 text-xs font-medium uppercase tracking-widest text-muted-foreground"
        >
          <Link href="/" className="hover:text-primary transition-colors">
            Home
          </Link>
          <ChevronRight className="h-3.5 w-3.5 opacity-50" />
          <Link href="/blog" className="hover:text-primary transition-colors">
            Intelligence
          </Link>
          <ChevronRight className="h-3.5 w-3.5 opacity-50" />
          <span className="max-w-[200px] truncate text-primary">
            {post.category}
          </span>
        </motion.nav>

        {/* Category badge */}
        <motion.div
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          className="mb-6 flex items-center gap-3"
        >
          <span className="inline-flex items-center gap-1.5 rounded-full bg-primary/10 px-3 py-1 text-xs font-bold uppercase tracking-wider text-primary ring-1 ring-primary/20">
            <CategoryIcon category={post.category} />
            {post.category}
          </span>
        </motion.div>

        {/* Title */}
        <motion.h1
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.1, duration: 0.8, ease: "easeOut" }}
          className="mb-8 text-4xl font-extrabold leading-[1.1] tracking-tight sm:text-6xl"
        >
          {post.title}
        </motion.h1>

        {/* Excerpt */}
        {post.excerpt && (
          <motion.p
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.2 }}
            className="mb-10 text-xl font-light leading-relaxed text-muted-foreground sm:text-2xl"
          >
            {post.excerpt}
          </motion.p>
        )}

        {/* Author + meta */}
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 0.3 }}
          className="flex flex-wrap items-center justify-between gap-6 border-y border-border/30 py-6"
        >
          <div className="flex items-center gap-4">
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-primary/10 text-sm font-bold text-primary ring-1 ring-primary/20 shadow-inner">
              {initials}
            </div>
            <div>
              <p className="text-base font-bold">{post.author}</p>
              <p className="text-xs font-medium uppercase tracking-wider text-primary">
                {post.author_role}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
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

      {/* ── Cover Image ── */}
      {post.cover_image && (
        <section className="mx-auto max-w-5xl px-6 pb-16">
          <motion.div
            initial={{ opacity: 0, scale: 0.95 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ delay: 0.4, duration: 0.8 }}
            className="overflow-hidden rounded-[2.5rem] bg-muted/20 shadow-2xl ring-1 ring-white/10"
          >
            <img
              src={post.cover_image}
              alt={post.title}
              className="h-96 w-full object-cover sm:h-[500px]"
              onError={(e) => {
                (e.target as HTMLImageElement).style.display = "none";
              }}
            />
          </motion.div>
        </section>
      )}

      {/* ── Article body + TOC sidebar ── */}
      <motion.div
        initial={{ opacity: 0, y: 30 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: 0.5, duration: 0.8 }}
        className="mx-auto max-w-7xl px-6 pb-16"
      >
        <div className="lg:grid lg:grid-cols-[1fr_288px] lg:gap-12 xl:gap-20">
          <article className="min-w-0">
            <ArticleBody content={post.content} />
          </article>
          {toc.length > 2 && (
            <TOCSidebar items={toc} activeId={activeId} />
          )}
        </div>
      </motion.div>

      {/* ── Social share + Tags ── */}
      <section className="mx-auto max-w-3xl px-6 pb-16">
        <div className="flex flex-col gap-5 rounded-3xl border border-border/30 bg-card/20 p-6 backdrop-blur-sm sm:flex-row sm:items-center sm:justify-between">
          <SocialShare title={post.title} />
          {post.tags && post.tags.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              {post.tags.map((t) => (
                <Link
                  key={t}
                  href={`/blog?tag=${encodeURIComponent(t)}`}
                  className="inline-flex items-center gap-1 rounded-full border border-border/50 bg-muted/20 px-3 py-1 text-[11px] font-medium text-muted-foreground transition-all hover:border-primary/50 hover:bg-primary/10 hover:text-primary"
                >
                  <Tag className="h-3 w-3" />
                  {t}
                </Link>
              ))}
            </div>
          )}
        </div>
      </section>

      {/* ── FAQ ── */}
      {post.faq && post.faq.length > 0 && (
        <section className="mx-auto max-w-3xl px-6 pb-20">
          <div className="relative overflow-hidden rounded-3xl border border-white/5 bg-card/40 p-8 shadow-2xl backdrop-blur-xl sm:p-12">
            <div className="pointer-events-none absolute -right-24 -top-24 h-48 w-48 rounded-full bg-primary/20 blur-[80px]" />
            <div className="mb-8 flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10 text-primary ring-1 ring-primary/20">
                <MessageCircleQuestion className="h-5 w-5" />
              </div>
              <h2 className="text-2xl font-bold">Frequently Asked Questions</h2>
            </div>
            <div className="space-y-4">
              {post.faq.map((item, i) => (
                <div
                  key={i}
                  className={`rounded-2xl border transition-colors duration-300 ${
                    openFaq === i
                      ? "border-primary/40 bg-primary/5"
                      : "border-border/40 hover:border-border"
                  }`}
                >
                  <button
                    onClick={() => setOpenFaq(openFaq === i ? null : i)}
                    className="flex w-full items-center justify-between px-6 py-5 text-left font-semibold outline-none"
                  >
                    <span className="text-base">{item.question}</span>
                    <motion.span
                      animate={{ rotate: openFaq === i ? 180 : 0 }}
                      className={`ml-4 flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${
                        openFaq === i
                          ? "bg-primary text-primary-foreground"
                          : "bg-muted text-muted-foreground"
                      }`}
                    >
                      ▼
                    </motion.span>
                  </button>
                  <AnimatePresence>
                    {openFaq === i && (
                      <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: "auto", opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        className="overflow-hidden"
                      >
                        <div className="border-t border-primary/10 px-6 pb-6 pt-4 leading-relaxed text-muted-foreground">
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

      {/* ── Back link ── */}
      <section className="mx-auto max-w-3xl px-6 pb-20">
        <Link
          href="/blog"
          className="inline-flex items-center gap-2 text-sm font-medium text-muted-foreground transition-colors hover:text-primary"
        >
          <ArrowLeft className="h-4 w-4" /> Back to Intelligence Base
        </Link>
      </section>

      <Footer />
    </main>
  );
}
