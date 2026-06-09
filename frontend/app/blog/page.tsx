"use client";

import { useEffect, useRef, useState } from "react";
import { motion, useInView, useMotionTemplate, useMotionValue, useScroll, useTransform, type Variants } from "framer-motion";
import {
  BookOpen, ArrowRight, Clock, TrendingUp, Brain, Shield, Code2,
  Loader2, AlertTriangle, RefreshCw, Sparkles,
} from "lucide-react";
import Link from "next/link";
import { Navigation, Footer } from "../page";

// ── Animation helpers ─────────────────────────────────────────────────────────
const fadeUp: Variants = {
  hidden:  { opacity: 0, y: 30, filter: "blur(4px)" },
  visible: { opacity: 1, y: 0, filter: "blur(0px)", transition: { duration: 0.7, ease: [0.16, 1, 0.3, 1] } },
};
const stagger: Variants = {
  hidden:  {},
  visible: { transition: { staggerChildren: 0.1, delayChildren: 0.1 } },
};

function AnimSection({ children, className }: { children: React.ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-10% 0px" });
  return (
    <motion.div ref={ref} initial="hidden" animate={inView ? "visible" : "hidden"} variants={stagger} className={className}>
      {children}
    </motion.div>
  );
}

// ── Glow Effect Wrapper ───────────────────────────────────────────────────────
function GlowCard({ children, className }: { children: React.ReactNode, className?: string }) {
  const mouseX = useMotionValue(0);
  const mouseY = useMotionValue(0);

  function handleMouseMove({ currentTarget, clientX, clientY }: React.MouseEvent) {
    const { left, top } = currentTarget.getBoundingClientRect();
    mouseX.set(clientX - left);
    mouseY.set(clientY - top);
  }

  return (
    <div
      className={`group relative overflow-hidden rounded-3xl border border-white/5 bg-card/40 backdrop-blur-xl transition-all duration-500 hover:border-primary/30 hover:shadow-2xl hover:shadow-primary/10 ${className || ""}`}
      onMouseMove={handleMouseMove}
    >
      <motion.div
        className="pointer-events-none absolute -inset-px opacity-0 transition-opacity duration-300 group-hover:opacity-100"
        style={{
          background: useMotionTemplate`
            radial-gradient(
              600px circle at ${mouseX}px ${mouseY}px,
              oklch(0.72 0.19 160 / 0.15),
              transparent 80%
            )
          `,
        }}
      />
      {children}
    </div>
  );
}

// ── Icon map for categories ───────────────────────────────────────────────────
function CategoryIcon({ category, className }: { category: string; className?: string }) {
  const cls = className ?? "h-5 w-5";
  if (category?.includes("AI") || category?.includes("Model")) return <Brain className={cls} />;
  if (category?.includes("Security"))   return <Shield className={cls} />;
  if (category?.includes("Engineering")) return <Code2 className={cls} />;
  return <TrendingUp className={cls} />;
}

const API = process.env.NEXT_PUBLIC_API_URL ?? "";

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
    return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  } catch { return iso; }
}

// ── Blog card ─────────────────────────────────────────────────────────────────
function BlogCard({ post }: { post: BlogPost }) {
  return (
    <motion.div variants={fadeUp} className="h-full">
      <Link href={`/blog/${post.slug}`} className="block h-full outline-none">
        <GlowCard className="flex h-full flex-col p-6 sm:p-8">
          <div className="relative mb-6 flex items-start justify-between z-10">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary ring-1 ring-primary/20 transition-transform duration-500 group-hover:scale-110 group-hover:bg-primary/20">
              <CategoryIcon category={post.category} className="h-5 w-5" />
            </div>
            <div className="flex items-center gap-1.5 rounded-full bg-white/5 px-3 py-1 text-[11px] font-medium text-muted-foreground backdrop-blur-md ring-1 ring-white/10 transition-colors group-hover:bg-white/10 group-hover:text-foreground">
              <Clock className="h-3 w-3" />{post.read_time}
            </div>
          </div>
          
          <div className="mb-3 flex flex-wrap gap-2 z-10">
            <span className="rounded-full bg-primary/10 px-2.5 py-0.5 text-[10px] font-bold tracking-wide text-primary uppercase">
              {post.category}
            </span>
          </div>
          
          <h3 className="mb-3 flex-1 text-xl font-bold leading-snug tracking-tight text-foreground transition-colors group-hover:text-primary line-clamp-2 z-10">
            {post.title}
          </h3>
          <p className="mb-6 text-sm leading-relaxed text-muted-foreground line-clamp-3 z-10">
            {post.excerpt}
          </p>
          
          <div className="mt-auto flex items-center justify-between border-t border-border/40 pt-5 z-10">
            <div className="flex items-center gap-3">
              <div className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/10 text-xs font-bold text-primary ring-1 ring-primary/20">
                {post.author_initials || post.author.split(" ").map(n => n[0]).join("").slice(0, 2)}
              </div>
              <div className="flex flex-col">
                <span className="text-xs font-semibold text-foreground">{post.author}</span>
                <span className="text-[10px] text-muted-foreground">{formatDate(post.published_at)}</span>
              </div>
            </div>
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/10 text-primary opacity-0 transition-all duration-300 group-hover:opacity-100 group-hover:translate-x-1">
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
      <Link href={`/blog/${post.slug}`} className="block outline-none"
            onMouseEnter={() => setIsHovered(true)} onMouseLeave={() => setIsHovered(false)}>
        <div className="group relative overflow-hidden rounded-[2.5rem] border border-white/5 bg-black/40 shadow-2xl transition-all duration-700 hover:border-primary/40 hover:shadow-primary/20">
          
          {/* Background Image with Parallax */}
          {post.cover_image ? (
            <motion.div style={{ y: yParallax }} className="absolute -inset-10 z-0">
              <img src={post.cover_image} alt="" className="h-full w-full object-cover opacity-30 transition-transform duration-1000 ease-out group-hover:scale-105" />
              <div className="absolute inset-0 bg-gradient-to-t from-background via-background/80 to-transparent" />
            </motion.div>
          ) : (
            <div className="absolute inset-0 z-0 opacity-20">
              <div className="absolute -right-20 -top-20 h-96 w-96 rounded-full bg-primary blur-[120px]" />
              <div className="absolute -bottom-20 -left-20 h-96 w-96 rounded-full bg-accent blur-[120px]" />
            </div>
          )}

          {/* Glassmorphism Content */}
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
                  <Clock className="h-3 w-3" />{post.read_time}
                </span>
              </motion.div>
              
              <h2 className="mb-5 text-3xl font-extrabold leading-[1.15] tracking-tight text-white sm:text-5xl line-clamp-2">
                {post.title}
              </h2>
              <p className="mb-8 max-w-2xl text-base leading-relaxed text-zinc-300 line-clamp-3 sm:text-lg">
                {post.excerpt}
              </p>
              
              <div className="flex flex-wrap items-center justify-between gap-6">
                <div className="flex items-center gap-4">
                  <div className="flex h-12 w-12 items-center justify-center rounded-full bg-white/10 text-sm font-bold text-white backdrop-blur-md ring-1 ring-white/20">
                    {post.author_initials || post.author.split(" ").map(n => n[0]).join("").slice(0, 2)}
                  </div>
                  <div>
                    <p className="text-sm font-bold text-white">{post.author}</p>
                    <p className="text-xs text-zinc-400">{formatDate(post.published_at)}</p>
                  </div>
                </div>
                
                {/* Magnetic Button simulation via framer-motion */}
                <motion.div 
                  whileHover={{ scale: 1.05 }} whileTap={{ scale: 0.95 }}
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
                className="flex h-48 w-48 items-center justify-center rounded-full bg-white/5 text-white backdrop-blur-2xl ring-1 ring-white/20 shadow-2xl"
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

// ── Page ──────────────────────────────────────────────────────────────────────
export default function BlogPage() {
  const [posts, setPosts]           = useState<BlogPost[]>([]);
  const [categories, setCategories] = useState<string[]>(["All"]);
  const [active, setActive]         = useState("All");
  const [loading, setLoading]       = useState(true);
  const [error, setError]           = useState<string | null>(null);

  const fetchPosts = async (cat?: string) => {
    setLoading(true);
    setError(null);
    try {
      const url = cat && cat !== "All"
        ? `${API}/api/blogs?limit=50&category=${encodeURIComponent(cat)}`
        : `${API}/api/blogs?limit=50`;
      const res = await fetch(url);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const list: BlogPost[] = data.blogs ?? [];
      setPosts(list);

      // Build category list from first full load
      if (!cat || cat === "All") {
        const cats = Array.from(new Set(list.map(p => p.category))).filter(Boolean);
        setCategories(["All", ...cats]);
      }
    } catch (e: any) {
      setError("Couldn't load posts right now — please try again.");
      setPosts(STATIC_FALLBACK);
      setCategories(["All", "Market Intelligence", "AI & Models", "Engineering"]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchPosts(); }, []);

  const handleCategory = (cat: string) => {
    setActive(cat);
    fetchPosts(cat);
  };

  const featured  = posts.find(p => p.featured) ?? posts[0] ?? null;
  const restPosts = posts.filter(p => p !== featured);

  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground selection:bg-primary/30">
      <Navigation />

      {/* ── Dynamic Hero Background ── */}
      <div className="absolute inset-x-0 top-0 h-[600px] overflow-hidden pointer-events-none">
        <motion.div 
          initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 2 }}
          className="absolute inset-0 bg-[radial-gradient(ellipse_80%_80%_at_50%_-20%,rgba(120,119,198,0.15),rgba(255,255,255,0))]" 
        />
        <div className="absolute inset-0 bg-[url('/noise.png')] opacity-[0.03] mix-blend-overlay" />
      </div>

      {/* ── Hero header ── */}
      <section className="relative mx-auto max-w-6xl px-6 pb-16 pt-40">
        <motion.div initial="hidden" animate="visible" variants={stagger} className="text-center">
          <motion.div variants={fadeUp} className="mb-8 flex justify-center">
            <div className="inline-flex items-center gap-2.5 rounded-full border border-primary/30 bg-primary/10 px-5 py-2 text-sm font-semibold text-primary backdrop-blur-md shadow-[0_0_20px_rgba(var(--primary-rgb),0.2)]">
              <BookOpen className="h-4 w-4" />
              Intelligence, not noise.
            </div>
          </motion.div>
          
          <motion.h1 variants={fadeUp} className="text-5xl font-extrabold tracking-tighter sm:text-7xl lg:text-8xl">
            The ERA{" "}
            <span className="bg-clip-text text-transparent bg-gradient-to-br from-primary via-primary/80 to-accent relative inline-block">
              Intelligence
              <motion.div 
                initial={{ width: 0 }} animate={{ width: "100%" }} transition={{ duration: 1, delay: 0.5, ease: "easeOut" }}
                className="absolute -bottom-2 left-0 h-1 bg-gradient-to-r from-primary to-transparent" 
              />
            </span>
          </motion.h1>
          
          <motion.p variants={fadeUp} className="mx-auto mt-8 max-w-2xl text-lg text-muted-foreground sm:text-xl leading-relaxed">
            Deep dives on algorithmic markets, generative models, engineering decisions, and the mechanics of an institutional edge.
          </motion.p>
        </motion.div>
      </section>

      {/* ── Error banner ── */}
      {error && (
        <div className="mx-auto max-w-6xl px-6 pb-8 relative z-20">
          <motion.div initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} className="flex items-center gap-3 rounded-2xl border border-red-500/20 bg-red-500/10 px-5 py-4 text-sm font-medium text-red-500 backdrop-blur-md shadow-xl">
            <AlertTriangle className="h-5 w-5 shrink-0" />
            {error}
            <button onClick={() => fetchPosts(active)} className="ml-auto flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider underline-offset-4 hover:underline">
              <RefreshCw className="h-3.5 w-3.5" /> Retry
            </button>
          </motion.div>
        </div>
      )}

      {/* ── Loading state ── */}
      {loading ? (
        <div className="mx-auto max-w-6xl px-6 pb-32 space-y-8 relative z-20">
          <div className="h-[400px] w-full animate-pulse rounded-[2.5rem] bg-muted/30" />
          <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
            {[...Array(3)].map((_, i) => (
              <div key={i} className="h-[300px] w-full animate-pulse rounded-3xl bg-muted/20" />
            ))}
          </div>
        </div>
      ) : (
        <div className="relative z-20">
          {/* ── Featured post ── */}
          {featured && (
            <section className="mx-auto max-w-6xl px-6 pb-16">
              <AnimSection>
                <FeaturedCard post={featured} />
              </AnimSection>
            </section>
          )}

          {/* ── Category filter ── */}
          <section className="mx-auto max-w-6xl px-6 pb-10 sticky top-24 z-30 pointer-events-none">
            <div className="pointer-events-auto flex flex-wrap gap-2 justify-center rounded-3xl bg-background/60 p-2 backdrop-blur-2xl border border-border/50 shadow-2xl mx-auto w-fit">
              {categories.map((cat) => (
                <button
                  key={cat}
                  onClick={() => handleCategory(cat)}
                  className={`relative rounded-2xl px-5 py-2 text-sm font-bold transition-colors ${
                    active === cat ? "text-primary-foreground" : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {active === cat && (
                    <motion.div layoutId="activeCategory" className="absolute inset-0 rounded-2xl bg-primary shadow-lg shadow-primary/25" />
                  )}
                  <span className="relative z-10">{cat}</span>
                </button>
              ))}
            </div>
          </section>

          {/* ── Post grid ── */}
          <section className="mx-auto max-w-6xl px-6 pb-32">
            {restPosts.length === 0 ? (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex flex-col items-center justify-center rounded-3xl border border-border/30 bg-card/20 py-32 text-center backdrop-blur-sm">
                <div className="flex h-20 w-20 items-center justify-center rounded-full bg-primary/10 text-primary mb-6 ring-1 ring-primary/20">
                  <Sparkles className="h-10 w-10" />
                </div>
                <h3 className="text-2xl font-bold mb-2">No intelligence found.</h3>
                <p className="text-muted-foreground max-w-md">Our quants are compiling new data for this category. Check back during the next market cycle.</p>
              </motion.div>
            ) : (
              <AnimSection className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
                {restPosts.map(post => <BlogCard key={post.id} post={post} />)}
              </AnimSection>
            )}
          </section>
        </div>
      )}

      <Footer />
    </main>
  );
}

// ── Static fallback (shown if API is down) ────────────────────────────────────
const STATIC_FALLBACK: BlogPost[] = [
  {
    id: "1", slug: "nifty50-analysis-2025",
    title: "Nifty 50 Analysis: What the Data Says for 2025",
    excerpt: "A quantitative deep-dive into the valuations, earnings growth, and macro tailwinds shaping India's flagship index this year.",
    author: "ERA Research Team", author_role: "Quantitative Analyst", author_initials: "ER",
    category: "Market Intelligence", tags: ["Nifty 50", "Analysis"], read_time: "8 min",
    published_at: new Date().toISOString(), featured: true, cover_image: "https://images.unsplash.com/photo-1611974789855-9c2a0a7236a3?auto=format&fit=crop&q=80&w=1920",
  },
  {
    id: "2", slug: "ai-trading-india",
    title: "How AI is Changing Retail Trading in India",
    excerpt: "From sentiment analysis to options pricing models — how machine learning is levelling the playing field for individual investors.",
    author: "ERA Research Team", author_role: "Quantitative Analyst", author_initials: "ER",
    category: "AI & Models", tags: ["AI", "Trading"], read_time: "6 min",
    published_at: new Date().toISOString(), featured: false, cover_image: "",
  },
  {
    id: "3", slug: "sip-guide-india-2025",
    title: "The Complete SIP Guide for Indian Investors (2025)",
    excerpt: "Step-up SIPs, index fund selection, tax implications, and the mathematical case for long-horizon investing.",
    author: "ERA Research Team", author_role: "Quantitative Analyst", author_initials: "ER",
    category: "Market Intelligence", tags: ["SIP", "Mutual Funds"], read_time: "10 min",
    published_at: new Date().toISOString(), featured: false, cover_image: "",
  },
];
