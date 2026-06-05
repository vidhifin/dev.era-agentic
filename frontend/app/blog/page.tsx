"use client";

import { useRef, useState } from "react";
import { motion, useInView, type Variants } from "framer-motion";
import { BookOpen, ArrowRight, Clock, Tag, TrendingUp, Brain, Shield, Code2 } from "lucide-react";
import Link from "next/link";
import { Navigation, Footer } from "../page";

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 24 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.6, ease: "easeOut" } },
};
const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.09, delayChildren: 0.05 } },
};

const CATEGORIES = ["All", "Market Intelligence", "AI & Models", "Security", "Engineering"];

const POSTS = [
  {
    slug: "neural-alpha-generation",
    category: "AI & Models",
    tag: "Deep Dive",
    title: "How ERA's Neural Alpha Engine Processes 10TB of Market Data Daily",
    excerpt: "An inside look at the four-model ensemble that fuses FinBERT sentiment, LSTM pattern recognition, macro-factor encoding, and cross-asset correlation into a single confidence-scored signal.",
    author: "Priya Ranganathan",
    authorRole: "Co-founder & CTO",
    date: "12 May 2025",
    readTime: "8 min",
    featured: true,
    icon: Brain,
  },
  {
    slug: "nse-microstructure",
    category: "Market Intelligence",
    tag: "Research",
    title: "NSE Microstructure: What Every Algo Trader Needs to Know in 2025",
    excerpt: "Circuit breakers, F&O expiry dynamics, SGX arbitrage windows, and co-location advantages — the mechanics that separate profitable strategies from noise.",
    author: "Vikram Sharma",
    authorRole: "Head of Markets",
    date: "29 Apr 2025",
    readTime: "12 min",
    featured: false,
    icon: TrendingUp,
  },
  {
    slug: "signal-accuracy-methodology",
    category: "AI & Models",
    tag: "Transparency",
    title: "Our 73.4% Signal Accuracy: How We Measure, What We Publish, and Why",
    excerpt: "Not all accuracy metrics are equal. We break down our hit-rate calculation, the rolling Sharpe weighting system, and why we publish full monthly attribution data.",
    author: "Anika Desai",
    authorRole: "Head of Data Science",
    date: "14 Apr 2025",
    readTime: "6 min",
    featured: false,
    icon: Brain,
  },
  {
    slug: "bank-grade-security",
    category: "Security",
    tag: "Engineering",
    title: "How We Secure ₹420 Crore of Routed Orders: ERA's Security Architecture",
    excerpt: "256-bit TLS everywhere, scoped OAuth for brokers, least-privilege internal access, and continuous authentication monitoring — the full stack.",
    author: "Priya Ranganathan",
    authorRole: "Co-founder & CTO",
    date: "2 Apr 2025",
    readTime: "9 min",
    featured: false,
    icon: Shield,
  },
  {
    slug: "fix-protocol-india",
    category: "Engineering",
    tag: "API",
    title: "Implementing FIX 4.4 for Indian Markets: Lessons from ERA's Institutional API",
    excerpt: "FIX protocol in Indian market context means NSE-specific session handling, MCX symbology quirks, and sub-5ms order flow. Here's what we learned building it.",
    author: "Priya Ranganathan",
    authorRole: "Co-founder & CTO",
    date: "19 Mar 2025",
    readTime: "11 min",
    featured: false,
    icon: Code2,
  },
  {
    slug: "sebi-algo-framework",
    category: "Market Intelligence",
    tag: "Regulatory",
    title: "SEBI's Algorithmic Trading Framework: What It Means for ERA Users",
    excerpt: "The 2024 SEBI circular on algo trading has significant implications for retail API traders. We break down the compliance requirements and how ERA is structured to keep you on the right side.",
    author: "Arjun Mehta",
    authorRole: "Co-founder & CEO",
    date: "5 Mar 2025",
    readTime: "7 min",
    featured: false,
    icon: TrendingUp,
  },
];

function AnimSection({ children, className }: { children: React.ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-8% 0px" });
  return (
    <motion.div ref={ref} initial="hidden" animate={inView ? "visible" : "hidden"} variants={stagger} className={className}>
      {children}
    </motion.div>
  );
}

export default function BlogPage() {
  const [activeCategory, setActiveCategory] = useState("All");
  const featured = POSTS.find((p) => p.featured)!;
  const rest = POSTS.filter((p) => !p.featured && (activeCategory === "All" || p.category === activeCategory));

  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <Navigation />

      {/* Header */}
      <section className="mx-auto max-w-5xl px-6 pb-12 pt-32">
        <motion.div initial="hidden" animate="visible" variants={stagger} className="text-center">
          <motion.div variants={fadeUp} className="mb-6 inline-flex items-center gap-2 rounded-full border border-border bg-card/50 px-4 py-1.5 text-sm text-muted-foreground backdrop-blur-md">
            <BookOpen className="h-3.5 w-3.5 text-primary" />
            Intelligence, not noise
          </motion.div>
          <motion.h1 variants={fadeUp} className="text-5xl font-extrabold tracking-tight sm:text-6xl">
            The ERA{" "}
            <span className="bg-clip-text text-transparent" style={{ backgroundImage: "linear-gradient(135deg, var(--primary), var(--accent))" }}>
              Intelligence Brief
            </span>
          </motion.h1>
          <motion.p variants={fadeUp} className="mx-auto mt-5 max-w-xl text-lg text-muted-foreground">
            Deep dives on markets, AI models, engineering decisions, and the mechanics of an institutional edge.
          </motion.p>
        </motion.div>
      </section>

      {/* Featured */}
      <section className="mx-auto max-w-5xl px-6 pb-12">
        <AnimSection>
          <motion.div variants={fadeUp} className="group relative overflow-hidden rounded-3xl border border-border bg-card/40 p-8 shadow-soft backdrop-blur-sm transition-all hover:shadow-float sm:p-10">
            <div className="pointer-events-none absolute right-0 top-0 h-64 w-64 rounded-full opacity-[0.06]" style={{ background: "radial-gradient(ellipse at center, var(--primary), transparent 70%)", filter: "blur(40px)" }} />
            <div className="relative flex flex-col gap-6 lg:flex-row lg:items-center">
              <div className="flex-1">
                <div className="mb-4 flex flex-wrap items-center gap-2">
                  <span className="rounded-full bg-primary/10 px-2.5 py-0.5 text-[11px] font-semibold text-primary">{featured.tag}</span>
                  <span className="text-xs text-muted-foreground">{featured.category}</span>
                  <span className="text-xs text-muted-foreground">·</span>
                  <span className="flex items-center gap-1 text-xs text-muted-foreground"><Clock className="h-3 w-3" />{featured.readTime}</span>
                </div>
                <h2 className="mb-3 text-2xl font-bold leading-snug sm:text-3xl">{featured.title}</h2>
                <p className="mb-5 text-sm leading-relaxed text-muted-foreground">{featured.excerpt}</p>
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-3">
                    <div className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/10 text-xs font-bold text-primary">
                      {featured.author.split(" ").map((n) => n[0]).join("")}
                    </div>
                    <div>
                      <p className="text-xs font-medium">{featured.author}</p>
                      <p className="text-[11px] text-muted-foreground">{featured.date}</p>
                    </div>
                  </div>
                  <Link href={`/blog/${featured.slug}`} className="inline-flex items-center gap-1.5 rounded-xl bg-primary px-5 py-2.5 text-sm font-bold text-primary-foreground transition-all hover:opacity-90">
                    Read <ArrowRight className="h-4 w-4" />
                  </Link>
                </div>
              </div>
              <div className="flex h-36 w-36 shrink-0 items-center justify-center rounded-2xl bg-primary/10 text-primary lg:h-44 lg:w-44">
                <featured.icon className="h-16 w-16 opacity-60" />
              </div>
            </div>
          </motion.div>
        </AnimSection>
      </section>

      {/* Filter */}
      <section className="mx-auto max-w-5xl px-6 pb-8">
        <div className="flex flex-wrap gap-2">
          {CATEGORIES.map((cat) => (
            <button
              key={cat}
              onClick={() => setActiveCategory(cat)}
              className={`rounded-full border px-4 py-1.5 text-sm font-medium transition-all ${activeCategory === cat ? "border-primary/40 bg-primary/10 text-primary" : "border-border bg-card/40 text-muted-foreground hover:border-border hover:text-foreground"}`}
            >
              {cat}
            </button>
          ))}
        </div>
      </section>

      {/* Post grid */}
      <section className="mx-auto max-w-5xl px-6 pb-28">
        <AnimSection className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {rest.map((post) => {
            const Icon = post.icon;
            return (
              <motion.div key={post.slug} variants={fadeUp} className="group flex flex-col rounded-2xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm transition-all hover:shadow-float">
                <div className="mb-4 flex items-start justify-between">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10 text-primary">
                    <Icon className="h-5 w-5" />
                  </div>
                  <div className="flex items-center gap-1 text-[11px] text-muted-foreground">
                    <Clock className="h-3 w-3" />{post.readTime}
                  </div>
                </div>
                <div className="mb-2 flex gap-2">
                  <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[10px] font-semibold text-primary">{post.tag}</span>
                  <span className="text-[10px] text-muted-foreground">{post.category}</span>
                </div>
                <h3 className="mb-2 flex-1 text-sm font-bold leading-snug">{post.title}</h3>
                <p className="mb-4 text-xs leading-relaxed text-muted-foreground line-clamp-3">{post.excerpt}</p>
                <div className="flex items-center justify-between border-t border-border pt-4">
                  <p className="text-[11px] text-muted-foreground">{post.author} · {post.date}</p>
                  <Link href={`/blog/${post.slug}`} className="flex items-center gap-1 text-xs font-semibold text-primary transition-all group-hover:gap-2">
                    Read <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                </div>
              </motion.div>
            );
          })}
        </AnimSection>
        {rest.length === 0 && (
          <p className="py-16 text-center text-muted-foreground">No posts in this category yet.</p>
        )}
      </section>

      <Footer />
    </main>
  );
}
