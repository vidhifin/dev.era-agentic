"use client";

import { useEffect, useRef, useState, useMemo } from "react";
import {
  motion,
  useInView,
  useMotionTemplate,
  useMotionValue,
  useScroll,
  useTransform,
  type Variants,
} from "framer-motion";
import {
  BookOpen,
  ArrowRight,
  Clock,
  TrendingUp,
  Brain,
  Shield,
  Code2,
  AlertTriangle,
  RefreshCw,
  Sparkles,
  Search,
  X,
  Tag,
  BarChart3,
} from "lucide-react";
import Link from "next/link";
import { Navigation, Footer } from "../page";
import { BLOG_POSTS } from "@/lib/blog-data";

// ── Animation helpers ─────────────────────────────────────────────────────────
const fadeUp: Variants = {
  hidden:  { opacity: 0, y: 30, filter: "blur(4px)" },
  visible: { opacity: 1, y: 0,  filter: "blur(0px)", transition: { duration: 0.7, ease: [0.16, 1, 0.3, 1] } },
};
const stagger: Variants = {
  hidden:  {},
  visible: { transition: { staggerChildren: 0.08, delayChildren: 0.05 } },
};

function AnimSection({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  const ref    = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-10% 0px" });
  return (
    <motion.div
      ref={ref}
      initial="hidden"
      animate={inView ? "visible" : "hidden"}
      variants={stagger}
      className={className}
    >
      {children}
    </motion.div>
  );
}

// ── Glow Card ─────────────────────────────────────────────────────────────────
function GlowCard({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  const mouseX = useMotionValue(0);
  const mouseY = useMotionValue(0);

  function handleMouseMove({ currentTarget, clientX, clientY }: React.MouseEvent) {
    const { left, top } = currentTarget.getBoundingClientRect();
    mouseX.set(clientX - left);
    mouseY.set(clientY - top);
  }

  return (
    <div
      className={`group relative overflow-hidden rounded-3xl border border-white/5 bg-card/40 backdrop-blur-xl transition-all duration-500 hover:border-primary/30 hover:shadow-2xl hover:shadow-primary/10 ${className ?? ""}`}
      onMouseMove={handleMouseMove}
    >
      <motion.div
        className="pointer-events-none absolute -inset-px opacity-0 transition-opacity duration-300 group-hover:opacity-100"
        style={{
          background: useMotionTemplate`radial-gradient(600px circle at ${mouseX}px ${mouseY}px, oklch(0.80 0.155 82 / 0.15), transparent 80%)`,
        }}
      />
      {children}
    </div>
  );
}

// ── Category icon ─────────────────────────────────────────────────────────────
function CategoryIcon({
  category,
  className,
}: {
  category: string;
  className?: string;
}) {
  const cls = className ?? "h-5 w-5";
  if (category?.includes("AI") || category?.includes("Model"))
    return <Brain className={cls} />;
  if (category?.includes("Security")) return <Shield className={cls} />;
  if (category?.includes("Engineering")) return <Code2 className={cls} />;
  return <TrendingUp className={cls} />;
}

// ── Types ─────────────────────────────────────────────────────────────────────
interface BlogPost {
  id: string;
  slug: string;
  title: string;
  excerpt: string;
  author: string;
  author_role: string;
  author_initials: string;
  category: string;
  tags: string[];
  read_time: string;
  published_at: string;
  featured: boolean;
  cover_image: string;
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString("en-IN", {
      day: "numeric",
      month: "short",
      year: "numeric",
    });
  } catch {
    return iso;
  }
}

// ── Blog card ─────────────────────────────────────────────────────────────────
function BlogCard({ post }: { post: BlogPost }) {
  return (
    <motion.div variants={fadeUp} className="h-full">
      <Link href={`/blog/${post.slug}`} className="block h-full outline-none">
        <GlowCard className="flex h-full flex-col p-6 sm:p-8">
          <div className="relative z-10 mb-6 flex items-start justify-between">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary ring-1 ring-primary/20 transition-transform duration-500 group-hover:scale-110 group-hover:bg-primary/20">
              <CategoryIcon category={post.category} className="h-5 w-5" />
            </div>
            <div className="flex items-center gap-1.5 rounded-full bg-white/5 px-3 py-1 text-[11px] font-medium text-muted-foreground backdrop-blur-md ring-1 ring-white/10 transition-colors group-hover:bg-white/10 group-hover:text-foreground">
              <Clock className="h-3 w-3" />
              {post.read_time}
            </div>
          </div>

          <div className="z-10 mb-3 flex flex-wrap gap-2">
            <span className="rounded-full bg-primary/10 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-primary">
              {post.category}
            </span>
          </div>

          <h3 className="z-10 mb-3 flex-1 line-clamp-2 text-xl font-bold leading-snug tracking-tight text-foreground transition-colors group-hover:text-primary">
            {post.title}
          </h3>
          <p className="z-10 mb-6 line-clamp-3 text-sm leading-relaxed text-muted-foreground">
            {post.excerpt}
          </p>

          <div className="z-10 mt-auto flex items-center justify-between border-t border-border/40 pt-5">
            <div className="flex items-center gap-3">
              <div className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/10 text-xs font-bold text-primary ring-1 ring-primary/20">
                {post.author_initials ||
                  post.author
                    .split(" ")
                    .map((n) => n[0])
                    .join("")
                    .slice(0, 2)}
              </div>
              <div className="flex flex-col">
                <span className="text-xs font-semibold text-foreground">
                  {post.author}
                </span>
                <span className="text-[10px] text-muted-foreground">
                  {formatDate(post.published_at)}
                </span>
              </div>
            </div>
            <div className="flex h-8 w-8 translate-x-0 items-center justify-center rounded-full bg-primary/10 text-primary opacity-0 transition-all duration-300 group-hover:translate-x-1 group-hover:opacity-100">
              <ArrowRight className="h-4 w-4" />
            </div>
          </div>
        </GlowCard>
      </Link>
    </motion.div>
  );
}

// ── Featured card ─────────────────────────────────────────────────────────────
function FeaturedCard({ post }: { post: BlogPost }) {
  const [isHovered, setIsHovered] = useState(false);
  const { scrollYProgress } = useScroll();
  const yParallax = useTransform(scrollYProgress, [0, 1], [0, 150]);

  return (
    <motion.div variants={fadeUp}>
      <Link
        href={`/blog/${post.slug}`}
        className="block outline-none"
        onMouseEnter={() => setIsHovered(true)}
        onMouseLeave={() => setIsHovered(false)}
      >
        <div className="group relative overflow-hidden rounded-[2.5rem] border border-white/5 bg-black/40 shadow-2xl transition-all duration-700 hover:border-primary/40 hover:shadow-primary/20">
          {post.cover_image ? (
            <motion.div style={{ y: yParallax }} className="absolute -inset-10 z-0">
              <img
                src={post.cover_image}
                alt=""
                className="h-full w-full object-cover opacity-30 transition-transform duration-1000 ease-out group-hover:scale-105"
              />
              <div className="absolute inset-0 bg-gradient-to-t from-background via-background/80 to-transparent" />
            </motion.div>
          ) : (
            <div className="absolute inset-0 z-0 opacity-20">
              <div className="absolute -right-20 -top-20 h-96 w-96 rounded-full bg-primary blur-[120px]" />
              <div className="absolute -bottom-20 -left-20 h-96 w-96 rounded-full bg-accent blur-[120px]" />
            </div>
          )}

          <div className="relative z-10 flex flex-col gap-8 p-8 sm:p-14 lg:flex-row lg:items-center">
            <div className="flex-1">
              <motion.div
                animate={{ y: isHovered ? -4 : 0 }}
                transition={{ type: "spring", stiffness: 300, damping: 20 }}
                className="mb-6 flex flex-wrap items-center gap-3"
              >
                <span className="inline-flex items-center gap-1.5 rounded-full bg-primary px-3 py-1 text-[11px] font-bold uppercase tracking-wider text-primary-foreground shadow-lg shadow-primary/20">
                  <Sparkles className="h-3 w-3" /> Featured
                </span>
                <span className="rounded-full bg-white/10 px-3 py-1 text-[11px] font-medium text-white backdrop-blur-md">
                  {post.category}
                </span>
                <span className="flex items-center gap-1 text-[11px] text-zinc-400">
                  <Clock className="h-3 w-3" />
                  {post.read_time}
                </span>
              </motion.div>

              <h2 className="mb-5 line-clamp-2 text-3xl font-extrabold leading-[1.15] tracking-tight text-white sm:text-5xl">
                {post.title}
              </h2>
              <p className="mb-8 line-clamp-3 max-w-2xl text-base leading-relaxed text-zinc-300 sm:text-lg">
                {post.excerpt}
              </p>

              <div className="flex flex-wrap items-center justify-between gap-6">
                <div className="flex items-center gap-4">
                  <div className="flex h-12 w-12 items-center justify-center rounded-full bg-white/10 text-sm font-bold text-white backdrop-blur-md ring-1 ring-white/20">
                    {post.author_initials ||
                      post.author
                        .split(" ")
                        .map((n) => n[0])
                        .join("")
                        .slice(0, 2)}
                  </div>
                  <div>
                    <p className="text-sm font-bold text-white">{post.author}</p>
                    <p className="text-xs text-zinc-400">
                      {formatDate(post.published_at)}
                    </p>
                  </div>
                </div>

                <motion.div
                  whileHover={{ scale: 1.05 }}
                  whileTap={{ scale: 0.95 }}
                  className="flex items-center gap-2 rounded-2xl bg-white px-6 py-3.5 text-sm font-bold text-black shadow-xl transition-colors hover:bg-zinc-200"
                >
                  Read Intelligence Report <ArrowRight className="h-4 w-4" />
                </motion.div>
              </div>
            </div>

            <div className="hidden shrink-0 lg:block">
              <motion.div
                animate={{ rotate: isHovered ? 5 : 0, scale: isHovered ? 1.1 : 1 }}
                transition={{ type: "spring", stiffness: 200, damping: 15 }}
                className="flex h-48 w-48 items-center justify-center rounded-full bg-white/5 text-white shadow-2xl backdrop-blur-2xl ring-1 ring-white/20"
              >
                <CategoryIcon category={post.category} className="h-20 w-20 opacity-80" />
              </motion.div>
            </div>
          </div>
        </div>
      </Link>
    </motion.div>
  );
}

// ── Tags Ticker ───────────────────────────────────────────────────────────────
function TagsTicker({ tags }: { tags: string[] }) {
  if (!tags.length) return null;
  const doubled = [...tags, ...tags]; // seamless loop
  return (
    <div className="relative overflow-hidden py-3 [mask-image:linear-gradient(to_right,transparent,black_10%,black_90%,transparent)]">
      <motion.div
        className="flex gap-3 w-max"
        animate={{ x: ["0%", "-50%"] }}
        transition={{ duration: 30, repeat: Infinity, ease: "linear" }}
      >
        {doubled.map((tag, i) => (
          <Link
            key={i}
            href={`/blog?tag=${encodeURIComponent(tag)}`}
            className="inline-flex shrink-0 items-center gap-1 rounded-full border border-border/40 bg-muted/20 px-3 py-1.5 text-[11px] font-medium text-muted-foreground transition-colors hover:border-primary/50 hover:bg-primary/10 hover:text-primary"
          >
            <Tag className="h-2.5 w-2.5" />
            {tag}
          </Link>
        ))}
      </motion.div>
    </div>
  );
}

// ── Stats Bar ─────────────────────────────────────────────────────────────────
function StatsBar({ total, categories }: { total: number; categories: number }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 0.4 }}
      className="mx-auto mt-10 flex w-fit items-center gap-6 rounded-2xl border border-border/30 bg-card/30 px-8 py-4 backdrop-blur-xl"
    >
      <div className="flex items-center gap-2 text-center">
        <BarChart3 className="h-4 w-4 text-primary" />
        <div>
          <span className="text-lg font-extrabold text-foreground">{total}</span>
          <span className="ml-1.5 text-xs text-muted-foreground">Articles</span>
        </div>
      </div>
      <div className="h-5 w-px bg-border/50" />
      <div className="flex items-center gap-2">
        <Sparkles className="h-4 w-4 text-primary" />
        <div>
          <span className="text-lg font-extrabold text-foreground">{categories}</span>
          <span className="ml-1.5 text-xs text-muted-foreground">Topics</span>
        </div>
      </div>
    </motion.div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────
export default function BlogPage() {
  const [posts, setPosts]           = useState<BlogPost[]>([]);
  const [categories, setCategories] = useState<string[]>(["All"]);
  const [active, setActive]         = useState("All");
  const [search, setSearch]         = useState("");
  const [loading, setLoading]       = useState(true);
  const [error, setError]           = useState<string | null>(null);

  const fetchPosts = async (cat?: string) => {
    setLoading(true);
    setError(null);
    // Pull live posts from the FastAPI backend (/api/blogs — reachable through the
    // proxy), then always merge in the bundled static posts so the page is never
    // empty. The Next.js /api/blog-posts route isn't reachable on this deployment
    // because the reverse proxy routes /api/* straight to FastAPI.
    let live: BlogPost[] = [];
    try {
      const url =
        cat && cat !== "All"
          ? `/api/blogs?limit=100&category=${encodeURIComponent(cat)}`
          : `/api/blogs?limit=100`;
      const res = await fetch(url);
      if (res.ok) {
        const data = await res.json();
        live = (data.blogs ?? []) as BlogPost[];
      }
    } catch {
      live = [];
    }
    const liveSlugs = new Set(live.map((p) => p.slug));
    const staticPosts = STATIC_FALLBACK.filter(
      (p) => !liveSlugs.has(p.slug) && (!cat || cat === "All" || p.category === cat),
    );
    const list = [...live, ...staticPosts].sort(
      (a, b) => new Date(b.published_at).getTime() - new Date(a.published_at).getTime(),
    );
    setPosts(list);
    if (!cat || cat === "All") {
      const cats = Array.from(new Set(list.map((p) => p.category))).filter(Boolean);
      setCategories(["All", ...cats]);
    }
    setLoading(false);
  };

  useEffect(() => {
    fetchPosts();
  }, []);

  const handleCategory = (cat: string) => {
    setActive(cat);
    setSearch("");
    fetchPosts(cat);
  };

  const featured = posts.find((p) => p.featured) ?? posts[0] ?? null;

  const restPosts = useMemo(() => {
    const base = posts.filter((p) => p !== featured);
    if (!search.trim()) return base;
    const q = search.toLowerCase();
    return base.filter(
      (p) =>
        p.title.toLowerCase().includes(q) ||
        p.excerpt.toLowerCase().includes(q) ||
        p.category.toLowerCase().includes(q) ||
        (p.tags ?? []).some((t) => t.toLowerCase().includes(q))
    );
  }, [posts, featured, search]);

  const allTags = useMemo(
    () => Array.from(new Set(posts.flatMap((p) => p.tags ?? []))).filter(Boolean),
    [posts]
  );

  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground selection:bg-primary/30">
      <Navigation />

      {/* Background gradient */}
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[700px] overflow-hidden">
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 2 }}
          className="absolute inset-0 bg-[radial-gradient(ellipse_80%_80%_at_50%_-20%,rgba(16,185,129,0.08),rgba(255,255,255,0))]"
        />
        {/* Floating orbs */}
        <motion.div
          animate={{ y: [0, -20, 0], scale: [1, 1.1, 1] }}
          transition={{ duration: 8, repeat: Infinity, ease: "easeInOut" }}
          className="absolute left-[15%] top-[30%] h-64 w-64 rounded-full bg-primary/5 blur-[80px]"
        />
        <motion.div
          animate={{ y: [0, 20, 0], scale: [1, 0.9, 1] }}
          transition={{ duration: 10, repeat: Infinity, ease: "easeInOut", delay: 2 }}
          className="absolute right-[15%] top-[20%] h-80 w-80 rounded-full bg-accent/5 blur-[100px]"
        />
      </div>

      {/* ── Hero ── */}
      <section className="relative mx-auto max-w-6xl px-6 pb-12 pt-40">
        <motion.div
          initial="hidden"
          animate="visible"
          variants={stagger}
          className="text-center"
        >
          <motion.div variants={fadeUp} className="mb-8 flex justify-center">
            <div className="inline-flex items-center gap-2.5 rounded-full border border-primary/30 bg-primary/10 px-5 py-2 text-sm font-semibold text-primary backdrop-blur-md shadow-[0_0_20px_rgba(16,185,129,0.2)]">
              <BookOpen className="h-4 w-4" />
              Intelligence, not noise.
            </div>
          </motion.div>

          <motion.h1
            variants={fadeUp}
            className="text-5xl font-extrabold tracking-tighter sm:text-7xl lg:text-8xl"
          >
            The Intrynsic{" "}
            <span className="relative inline-block bg-clip-text text-transparent bg-gradient-to-br from-primary via-primary/80 to-accent">
              Intelligence
              <motion.div
                initial={{ width: 0 }}
                animate={{ width: "100%" }}
                transition={{ duration: 1, delay: 0.5, ease: "easeOut" }}
                className="absolute -bottom-2 left-0 h-1 bg-gradient-to-r from-primary to-transparent"
              />
            </span>
          </motion.h1>

          <motion.p
            variants={fadeUp}
            className="mx-auto mt-8 max-w-2xl text-lg leading-relaxed text-muted-foreground sm:text-xl"
          >
            Deep dives on algorithmic markets, generative models, engineering
            decisions, and the mechanics of an institutional edge.
          </motion.p>

          {!loading && (
            <StatsBar
              total={posts.length}
              categories={categories.length - 1}
            />
          )}
        </motion.div>
      </section>

      {/* ── Tags ticker ── */}
      {!loading && allTags.length > 0 && (
        <section className="relative mx-auto max-w-6xl px-6 pb-8">
          <TagsTicker tags={allTags} />
        </section>
      )}

      {/* ── Error banner ── */}
      {error && (
        <div className="relative z-20 mx-auto max-w-6xl px-6 pb-8">
          <motion.div
            initial={{ opacity: 0, y: -10 }}
            animate={{ opacity: 1, y: 0 }}
            className="flex items-center gap-3 rounded-2xl border border-red-500/20 bg-red-500/10 px-5 py-4 text-sm font-medium text-red-500 backdrop-blur-md shadow-xl"
          >
            <AlertTriangle className="h-5 w-5 shrink-0" />
            {error}
            <button
              onClick={() => fetchPosts(active)}
              className="ml-auto flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider underline-offset-4 hover:underline"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Retry
            </button>
          </motion.div>
        </div>
      )}

      {/* ── Loading state ── */}
      {loading ? (
        <div className="relative z-20 mx-auto max-w-6xl space-y-8 px-6 pb-32">
          <div className="h-[400px] w-full animate-pulse rounded-[2.5rem] bg-muted/30" />
          <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
            {[...Array(6)].map((_, i) => (
              <div
                key={i}
                className="h-[300px] w-full animate-pulse rounded-3xl bg-muted/20"
                style={{ animationDelay: `${i * 0.1}s` }}
              />
            ))}
          </div>
        </div>
      ) : (
        <div className="relative z-20">
          {/* Featured post */}
          {featured && (
            <section className="mx-auto max-w-6xl px-6 pb-16">
              <AnimSection>
                <FeaturedCard post={featured} />
              </AnimSection>
            </section>
          )}

          {/* Category filter + Search */}
          <section className="sticky top-20 z-30 mx-auto max-w-6xl px-6 pb-8 pointer-events-none">
            <div className="pointer-events-auto flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-3xl bg-background/80 p-3 backdrop-blur-2xl border border-border/50 shadow-2xl">
              {/* Categories */}
              <div className="flex flex-wrap gap-1.5">
                {categories.map((cat) => (
                  <button
                    key={cat}
                    onClick={() => handleCategory(cat)}
                    className={`relative rounded-2xl px-4 py-2 text-xs font-bold transition-colors ${
                      active === cat
                        ? "text-primary-foreground"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    {active === cat && (
                      <motion.div
                        layoutId="activeCategory"
                        className="absolute inset-0 rounded-2xl bg-primary shadow-lg shadow-primary/25"
                      />
                    )}
                    <span className="relative z-10">{cat}</span>
                  </button>
                ))}
              </div>

              {/* Search input */}
              <div className="relative flex items-center">
                <Search className="absolute left-3 h-4 w-4 text-muted-foreground pointer-events-none" />
                <input
                  type="text"
                  placeholder="Search articles…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="h-9 w-full rounded-2xl border border-border/50 bg-muted/20 pl-9 pr-8 text-xs font-medium text-foreground placeholder:text-muted-foreground/60 outline-none focus:border-primary/50 focus:bg-primary/5 transition-colors sm:w-48 lg:w-56"
                />
                {search && (
                  <button
                    onClick={() => setSearch("")}
                    className="absolute right-2.5 text-muted-foreground hover:text-foreground"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>
          </section>

          {/* Search results label */}
          {search && (
            <div className="mx-auto max-w-6xl px-6 pb-4">
              <p className="text-sm text-muted-foreground">
                {restPosts.length === 0
                  ? `No results for "${search}"`
                  : `${restPosts.length} result${restPosts.length !== 1 ? "s" : ""} for "${search}"`}
              </p>
            </div>
          )}

          {/* Post grid */}
          <section className="mx-auto max-w-6xl px-6 pb-32">
            {restPosts.length === 0 ? (
              <motion.div
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                className="flex flex-col items-center justify-center rounded-3xl border border-border/30 bg-card/20 py-32 text-center backdrop-blur-sm"
              >
                <div className="mb-6 flex h-20 w-20 items-center justify-center rounded-full bg-primary/10 text-primary ring-1 ring-primary/20">
                  <Sparkles className="h-10 w-10" />
                </div>
                <h3 className="mb-2 text-2xl font-bold">
                  {search ? "No matches found." : "No intelligence found."}
                </h3>
                <p className="max-w-md text-muted-foreground">
                  {search
                    ? "Try a different search term or browse by category."
                    : "Our quants are compiling new data. Check back during the next market cycle."}
                </p>
                {search && (
                  <button
                    onClick={() => setSearch("")}
                    className="mt-6 flex items-center gap-2 rounded-2xl bg-primary px-6 py-2.5 text-sm font-bold text-primary-foreground"
                  >
                    <X className="h-4 w-4" /> Clear search
                  </button>
                )}
              </motion.div>
            ) : (
              <AnimSection className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
                {restPosts.map((post) => (
                  <BlogCard key={post.id} post={post} />
                ))}
              </AnimSection>
            )}
          </section>
        </div>
      )}

      <Footer />
    </main>
  );
}

// Static fallback
const STATIC_FALLBACK: BlogPost[] = BLOG_POSTS as BlogPost[];
