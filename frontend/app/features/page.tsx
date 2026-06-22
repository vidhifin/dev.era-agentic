"use client";

import { useRef, useState, useEffect } from "react";
import type { MouseEvent as ReactMouseEvent } from "react";
import {
  motion,
  useInView,
  useScroll,
  useTransform,
  type Variants,
} from "framer-motion";
import {
  Brain,
  Activity,
  Zap,
  Shield,
  BarChart3,
  Globe,
  Eye,
  Radio,
  ArrowRight,
  Sparkles,
  ChevronRight,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Navigation, Footer } from "../page";

// ─── Animation Variants ──────────────────────────────────────────────────────

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 28 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.65, ease: "easeOut" },
  },
};

const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.11, delayChildren: 0.05 } },
};

const cardIn: Variants = {
  hidden: { opacity: 0, y: 36, scale: 0.97 },
  visible: {
    opacity: 1,
    y: 0,
    scale: 1,
    transition: { duration: 0.65, ease: "easeOut" },
  },
};

const blurReveal: Variants = {
  hidden: { opacity: 0, filter: "blur(14px)" },
  visible: {
    opacity: 1,
    filter: "blur(0px)",
    transition: { duration: 0.95, ease: "easeOut", delay: 0.4 },
  },
};

// ─── Typewriter Hook ──────────────────────────────────────────────────────────

function useTypewriter(words: string[], speed = 80, pause = 2400) {
  const [text, setText] = useState("");
  const [wordIdx, setWordIdx] = useState(0);
  const [isDeleting, setIsDeleting] = useState(false);
  const currentWord = words[wordIdx % words.length];

  useEffect(() => {
    const delay = !isDeleting && text === currentWord ? pause : isDeleting ? speed / 2 : speed;
    const timer = setTimeout(() => {
      if (!isDeleting && text === currentWord) {
        setIsDeleting(true);
      } else if (isDeleting && text === "") {
        setIsDeleting(false);
        setWordIdx((i) => i + 1);
      } else {
        setText(isDeleting ? currentWord.slice(0, text.length - 1) : currentWord.slice(0, text.length + 1));
      }
    }, delay);
    return () => clearTimeout(timer);
  }, [text, isDeleting, currentWord, speed, pause]);

  return text;
}

// ─── Background Orbs ─────────────────────────────────────────────────────────

function BackgroundOrbs() {
  const { scrollYProgress } = useScroll();
  const y1 = useTransform(scrollYProgress, [0, 1], [0, 180]);
  const y2 = useTransform(scrollYProgress, [0, 1], [0, -110]);
  const y3 = useTransform(scrollYProgress, [0, 1], [0, 130]);
  const y4 = useTransform(scrollYProgress, [0, 1], [0, -80]);

  return (
    <div className="pointer-events-none fixed inset-0 z-0 overflow-hidden">
      {/* Emerald — top left */}
      <motion.div
        style={{
          y: y1,
          background: "radial-gradient(circle, oklch(0.80 0.155 82 / 0.15) 0%, transparent 70%)",
          filter: "blur(52px)",
        }}
        className="absolute -left-40 -top-40 h-[680px] w-[680px] rounded-full"
      />
      {/* Purple — top right */}
      <motion.div
        style={{
          y: y2,
          background: "radial-gradient(circle, oklch(0.55 0.22 250 / 0.12) 0%, transparent 70%)",
          filter: "blur(68px)",
        }}
        className="absolute -right-48 -top-24 h-[600px] w-[600px] rounded-full"
      />
      {/* Blue — mid left */}
      <motion.div
        style={{
          y: y3,
          background: "radial-gradient(circle, oklch(0.65 0.15 220 / 0.08) 0%, transparent 70%)",
          filter: "blur(80px)",
        }}
        className="absolute -left-20 top-[60%] h-[500px] w-[700px] rounded-full"
      />
      {/* Emerald — bottom right */}
      <motion.div
        style={{
          y: y4,
          background: "radial-gradient(circle, oklch(0.80 0.155 82 / 0.07) 0%, transparent 70%)",
          filter: "blur(90px)",
        }}
        className="absolute -bottom-20 -right-20 h-[480px] w-[640px] rounded-full"
      />
    </div>
  );
}

// ─── Spotlight Card ───────────────────────────────────────────────────────────

interface SpotlightCardProps {
  children: React.ReactNode;
  className?: string;
  glowColor?: string;
}

function SpotlightCard({
  children,
  className,
  glowColor = "oklch(0.80 0.155 82 / 0.1)",
}: SpotlightCardProps) {
  const [pos, setPos] = useState({ x: 0, y: 0 });
  const [hovered, setHovered] = useState(false);

  function onMouseMove(e: ReactMouseEvent<HTMLDivElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    setPos({ x: e.clientX - r.left, y: e.clientY - r.top });
  }

  return (
    <motion.div
      onMouseMove={onMouseMove}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      whileHover={{ scale: 1.025 }}
      transition={{ type: "spring", stiffness: 280, damping: 26 }}
      className={cn(
        "group relative overflow-hidden rounded-2xl border border-foreground/10 bg-foreground/[0.03] backdrop-blur-xl shadow-soft",
        "transition-all duration-300 hover:border-primary/40 hover:shadow-xl hover:shadow-primary/10",
        className
      )}
    >
      {/* Cursor spotlight gradient */}
      <div
        className="pointer-events-none absolute inset-0 transition-opacity duration-500"
        style={{
          opacity: hovered ? 1 : 0,
          background: `radial-gradient(520px circle at ${pos.x}px ${pos.y}px, ${glowColor}, transparent 40%)`,
        }}
      />
      {/* Bottom glow strip */}
      <div className="pointer-events-none absolute bottom-0 left-0 right-0 h-px bg-gradient-to-r from-transparent via-primary/30 to-transparent opacity-0 transition-opacity duration-500 group-hover:opacity-100" />
      {children}
    </motion.div>
  );
}

// ─── Section Label ────────────────────────────────────────────────────────────

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <div className="inline-flex items-center gap-2 rounded-full border border-primary/30 bg-primary/10 px-4 py-1.5 text-xs font-semibold uppercase tracking-widest text-primary">
      <Sparkles className="h-3 w-3" />
      {children}
    </div>
  );
}

// ─── Bento Data ───────────────────────────────────────────────────────────────

const bentoItems = [
  {
    id: "engine",
    title: "AI Valuation Engine",
    subtitle: "Multi-Model Intrinsic Value",
    description:
      "An agentic engine that classifies each company, picks the right models, and runs DCF, DDM, P/E, P/B, EV/EBITDA and more — step by step, with a transparent chain of reasoning and a weighted consensus fair value. Built on a decade of fundamentals across 5,000+ NSE & BSE companies.",
    icon: Brain,
    accentClass: "text-primary",
    borderClass: "border-primary/30",
    bgClass: "bg-primary/10",
    glow: "oklch(0.80 0.155 82 / 0.13)",
    metric: "10+",
    metricLabel: "Valuation Models",
    badge: "Core Intelligence",
    size: "large" as const,
  },
  {
    id: "data",
    title: "Deep Fundamentals",
    subtitle: "Decades of History",
    description:
      "Price history back to 1996 and ten years of financials — revenue, EPS, cash flows, balance sheets — for the whole NSE & BSE universe, kept current after every results season.",
    icon: Activity,
    accentClass: "text-blue-400",
    borderClass: "border-blue-400/30",
    bgClass: "bg-blue-400/10",
    glow: "oklch(0.65 0.15 220 / 0.13)",
    metric: "30-Yr",
    metricLabel: "Price History",
    badge: "Data",
    size: "small" as const,
  },
  {
    id: "sentiment",
    title: "Document Intelligence",
    subtitle: "Filings & Concalls, Distilled",
    description:
      "AI reads annual reports, earnings-call transcripts, and corporate filings, then answers your questions in plain English with citations — research grounded in primary sources.",
    icon: Eye,
    accentClass: "text-purple-400",
    borderClass: "border-purple-400/30",
    bgClass: "bg-purple-400/10",
    glow: "oklch(0.55 0.22 250 / 0.13)",
    metric: "RAG",
    metricLabel: "Source-Grounded",
    badge: "ERA Research",
    size: "small" as const,
  },
  {
    id: "risk",
    title: "Portfolio Analytics",
    subtitle: "Holdings, Allocation & Exposure",
    description:
      "See your holdings, returns, sector and market-cap exposure, and concentration at a glance — with valuation overlays that flag where your portfolio looks rich or cheap versus fair value.",
    icon: Shield,
    accentClass: "text-amber-400",
    borderClass: "border-amber-400/30",
    bgClass: "bg-amber-400/10",
    glow: "oklch(0.8 0.18 85 / 0.11)",
    metric: "360°",
    metricLabel: "Portfolio View",
    badge: "Portfolio",
    size: "wide" as const,
  },
];

// ─── Features Grid Data ───────────────────────────────────────────────────────

const features = [
  {
    title: "Intrinsic Value Engine",
    description:
      "DCF, DDM, P/E, P/B, EV/EBITDA and more, chosen per company and blended into a consensus fair value — with a transparent, step-by-step rationale you can actually follow and trust.",
    icon: Brain,
    accentClass: "text-primary",
    glow: "oklch(0.80 0.155 82 / 0.1)",
    tags: ["DCF", "DDM", "Consensus"],
    metric: "10+ Models",
  },
  {
    title: "Document & Filings Intelligence",
    description:
      "AI reads annual reports, earnings-call transcripts, and corporate filings, then answers your questions in plain English with citations back to the source — research grounded in primary documents.",
    icon: Radio,
    accentClass: "text-purple-400",
    glow: "oklch(0.55 0.22 250 / 0.1)",
    tags: ["NLP", "Filings", "Cited"],
    metric: "Source-Grounded",
  },
  {
    title: "Powerful Stock Screener",
    description:
      "Screen 5,000+ NSE & BSE companies by fundamentals and valuation — in plain English. P/E, ROE, debt, growth, market-cap and more, with one-click export to Excel.",
    icon: Zap,
    accentClass: "text-blue-400",
    glow: "oklch(0.65 0.15 220 / 0.1)",
    tags: ["Fundamental", "Valuation", "Export"],
    metric: "5,000+ Stocks",
  },
  {
    title: "Portfolio Analytics",
    description:
      "See your holdings, returns, sector and market-cap exposure, and concentration in one place — with valuation overlays that flag where your portfolio looks rich or cheap versus fair value.",
    icon: Shield,
    accentClass: "text-amber-400",
    glow: "oklch(0.8 0.18 85 / 0.1)",
    tags: ["Holdings", "Allocation", "Exposure"],
    metric: "360° View",
  },
  {
    title: "Sector & Peer Analysis",
    description:
      "Benchmark any company against its sector and closest peers on growth, margins, returns, and valuation — so you know whether a number is genuinely good or just average for the industry.",
    icon: BarChart3,
    accentClass: "text-amber-400",
    glow: "oklch(0.72 0.15 190 / 0.1)",
    tags: ["Peers", "Benchmarks", "Sectors"],
    metric: "Peer-Ranked",
  },
  {
    title: "Macro Context",
    description:
      "India macro overlays — Nifty, VIX, Repo Rate, CPI inflation, USD/INR, Brent crude, FII/DII flows — to frame the backdrop behind every company you research.",
    icon: Globe,
    accentClass: "text-indigo-400",
    glow: "oklch(0.6 0.18 270 / 0.1)",
    tags: ["FII/DII", "Repo", "CPI"],
    metric: "Live Macro",
  },
];

// ─── Hero Section ─────────────────────────────────────────────────────────────

function HeroSection() {
  const typed = useTypewriter(["Clarity", "Insight", "Conviction", "Research", "Discipline"]);

  return (
    <section className="relative z-10 pb-16 pt-36 text-center">
      <motion.div
        initial="hidden"
        animate="visible"
        variants={stagger}
        className="mx-auto max-w-5xl px-6"
      >
        <motion.div variants={fadeUp} className="mb-7">
          <SectionLabel>Institutional-Grade AI Platform</SectionLabel>
        </motion.div>

        <motion.h1
          variants={fadeUp}
          className="mb-7 text-3xl font-bold leading-[1.08] tracking-tight sm:text-6xl lg:text-7xl"
        >
          The Unfair
          <br />
          <span className="bg-gradient-to-r from-primary via-amber-400 to-amber-400 bg-clip-text text-transparent">
            {typed}
            <span className="ml-0.5 inline-block w-[3px] animate-pulse bg-primary align-baseline">
              &nbsp;
            </span>
          </span>{" "}
          Advantage.
        </motion.h1>

        <motion.p
          variants={blurReveal}
          className="mx-auto max-w-2xl text-lg leading-relaxed text-muted-foreground sm:text-xl"
        >
          Intrynsic brings together intrinsic-value models, fundamental data, filings analysis, and
          portfolio insight into a single research layer — giving every investor the depth that
          was once reserved for institutional research desks.
        </motion.p>

        <motion.div
          variants={fadeUp}
          className="mt-10 flex flex-col items-center gap-4 sm:flex-row sm:justify-center"
        >
          <motion.a
            href="/dashboard"
            whileHover={{ scale: 1.04 }}
            whileTap={{ scale: 0.97 }}
            className="inline-flex items-center gap-2 rounded-xl bg-primary px-7 py-3.5 text-sm font-semibold text-primary-foreground shadow-lg shadow-primary/30 transition-shadow hover:shadow-primary/50"
          >
            Start Your Research
            <ArrowRight className="h-4 w-4" />
          </motion.a>
          <motion.a
            href="/pricing"
            whileHover={{ scale: 1.04 }}
            whileTap={{ scale: 0.97 }}
            className="inline-flex items-center gap-2 rounded-xl border border-foreground/15 bg-foreground/5 px-7 py-3.5 text-sm font-semibold backdrop-blur-sm transition-colors hover:border-foreground/30 hover:bg-foreground/10"
          >
            View Plans
            <ChevronRight className="h-4 w-4" />
          </motion.a>
        </motion.div>

        {/* Stats row */}
        <motion.div
          initial="hidden"
          animate="visible"
          variants={stagger}
          className="mt-16 grid grid-cols-2 gap-4 sm:grid-cols-4"
        >
          {[
            { value: "5,000+", label: "NSE & BSE Stocks" },
            { value: "30-Yr", label: "Price History" },
            { value: "10+", label: "Valuation Models" },
            { value: "10-Yr", label: "Fundamentals" },
          ].map((stat) => (
            <motion.div
              key={stat.label}
              variants={fadeUp}
              className="rounded-xl border border-foreground/8 bg-foreground/[0.03] p-4 text-center backdrop-blur-sm"
            >
              <div className="bg-gradient-to-r from-foreground to-foreground/70 bg-clip-text text-2xl font-bold text-transparent sm:text-3xl">
                {stat.value}
              </div>
              <div className="mt-1 text-xs text-muted-foreground">{stat.label}</div>
            </motion.div>
          ))}
        </motion.div>
      </motion.div>
    </section>
  );
}

// ─── Bento Section ────────────────────────────────────────────────────────────

function BentoSection() {
  const ref = useRef<HTMLElement>(null);
  const inView = useInView(ref, { once: true, margin: "-8%" });

  const large = bentoItems.find((i) => i.size === "large")!;
  const smalls = bentoItems.filter((i) => i.size === "small");
  const wide = bentoItems.find((i) => i.size === "wide")!;

  return (
    <section ref={ref} className="relative z-10 py-16">
      <div className="mx-auto max-w-7xl px-6">
        <motion.div
          initial="hidden"
          animate={inView ? "visible" : "hidden"}
          variants={stagger}
          className="mb-12 text-center"
        >
          <motion.div variants={fadeUp} className="mb-4">
            <SectionLabel>Platform Core</SectionLabel>
          </motion.div>
          <motion.h2
            variants={fadeUp}
            className="text-3xl font-bold tracking-tight sm:text-4xl"
          >
            Four Systems.{" "}
            <span className="bg-gradient-to-r from-primary to-amber-400 bg-clip-text text-transparent">
              One Unified Edge.
            </span>
          </motion.h2>
          <motion.p
            variants={fadeUp}
            className="mx-auto mt-3 max-w-lg text-muted-foreground"
          >
            Each layer is independently rigorous. Together, they turn raw filings and prices into
            clear, defensible investment conviction.
          </motion.p>
        </motion.div>

        <motion.div
          initial="hidden"
          animate={inView ? "visible" : "hidden"}
          variants={stagger}
          className="grid gap-4 lg:grid-cols-4"
          style={{ gridAutoRows: "minmax(180px, auto)" }}
        >
          {/* Large card — AI Trading Engine — col-span-2 row-span-2 */}
          <motion.div variants={cardIn} className="lg:col-span-2 lg:row-span-2">
            <SpotlightCard glowColor={large.glow} className="h-full p-8">
              <div className="flex h-full flex-col justify-between">
                <div>
                  <div className="mb-6 flex items-start justify-between">
                    <div
                      className={cn(
                        "flex h-12 w-12 items-center justify-center rounded-xl border",
                        large.borderClass,
                        large.bgClass
                      )}
                    >
                      <large.icon className={cn("h-6 w-6", large.accentClass)} />
                    </div>
                    <span className="rounded-full border border-primary/30 bg-primary/10 px-3 py-1 text-xs font-semibold text-primary">
                      {large.badge}
                    </span>
                  </div>
                  <h3 className="mb-1.5 text-2xl font-bold">{large.title}</h3>
                  <p className={cn("mb-4 text-sm font-semibold tracking-wide", large.accentClass)}>
                    {large.subtitle}
                  </p>
                  <p className="leading-relaxed text-muted-foreground">{large.description}</p>
                </div>

                <div className="mt-8 flex items-end justify-between border-t border-foreground/10 pt-6">
                  <div>
                    <div className="bg-gradient-to-r from-primary to-amber-400 bg-clip-text text-4xl font-bold tracking-tight text-transparent">
                      {large.metric}
                    </div>
                    <div className="mt-1 text-sm text-muted-foreground">{large.metricLabel}</div>
                  </div>
                  <motion.div
                    className="flex h-9 w-9 items-center justify-center rounded-full border border-primary/30 bg-primary/10 text-primary"
                    whileHover={{ rotate: 45, scale: 1.12 }}
                    transition={{ type: "spring", stiffness: 400, damping: 20 }}
                  >
                    <ArrowRight className="h-4 w-4" />
                  </motion.div>
                </div>
              </div>
            </SpotlightCard>
          </motion.div>

          {/* Two small cards — Real-Time Data & Sentiment AI */}
          {smalls.map((item) => (
            <motion.div key={item.id} variants={cardIn}>
              <SpotlightCard glowColor={item.glow} className="h-full p-6">
                <div className="flex h-full flex-col justify-between">
                  <div>
                    <div className="mb-4 flex items-center gap-3">
                      <div
                        className={cn(
                          "flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl border",
                          item.borderClass,
                          item.bgClass
                        )}
                      >
                        <motion.div
                          whileHover={{ rotate: 12 }}
                          transition={{ type: "spring", stiffness: 400 }}
                        >
                          <item.icon className={cn("h-5 w-5", item.accentClass)} />
                        </motion.div>
                      </div>
                      <div>
                        <div className="text-sm font-semibold">{item.title}</div>
                        <div className={cn("text-xs", item.accentClass)}>{item.subtitle}</div>
                      </div>
                    </div>
                    <p className="text-sm leading-relaxed text-muted-foreground">
                      {item.description}
                    </p>
                  </div>
                  <div className="mt-4 flex items-baseline gap-2 border-t border-foreground/8 pt-4">
                    <span className={cn("text-2xl font-bold", item.accentClass)}>
                      {item.metric}
                    </span>
                    <span className="text-xs text-muted-foreground">{item.metricLabel}</span>
                  </div>
                </div>
              </SpotlightCard>
            </motion.div>
          ))}

          {/* Wide card — Risk Management — col-span-2 */}
          <motion.div variants={cardIn} className="lg:col-span-2">
            <SpotlightCard glowColor={wide.glow} className="h-full p-6">
              <div className="flex h-full flex-col justify-between sm:flex-row sm:items-center sm:gap-6">
                <div
                  className={cn(
                    "mb-4 flex h-14 w-14 flex-shrink-0 items-center justify-center rounded-xl border sm:mb-0",
                    wide.borderClass,
                    wide.bgClass
                  )}
                >
                  <motion.div whileHover={{ rotate: -12 }} transition={{ type: "spring", stiffness: 400 }}>
                    <wide.icon className={cn("h-7 w-7", wide.accentClass)} />
                  </motion.div>
                </div>
                <div className="flex-1">
                  <div className="flex flex-col gap-1 sm:flex-row sm:items-start sm:justify-between">
                    <div>
                      <h3 className="font-bold">{wide.title}</h3>
                      <p className={cn("text-xs", wide.accentClass)}>{wide.subtitle}</p>
                    </div>
                    <div className="sm:text-right">
                      <div className={cn("text-2xl font-bold", wide.accentClass)}>
                        {wide.metric}
                      </div>
                      <div className="text-xs text-muted-foreground">{wide.metricLabel}</div>
                    </div>
                  </div>
                  <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
                    {wide.description}
                  </p>
                </div>
              </div>
            </SpotlightCard>
          </motion.div>
        </motion.div>
      </div>
    </section>
  );
}

// ─── Individual Feature Card ──────────────────────────────────────────────────

function makeCardVariants(delay: number): Variants {
  return {
    hidden: { opacity: 0, y: 36, scale: 0.97 },
    visible: {
      opacity: 1,
      y: 0,
      scale: 1,
      transition: { duration: 0.65, delay, ease: "easeOut" },
    },
  };
}

function FeatureCard({
  feature,
  index,
}: {
  feature: (typeof features)[0];
  index: number;
}) {
  const Icon = feature.icon;
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-5%" });
  const cardVariants = makeCardVariants((index % 3) * 0.1);

  return (
    <motion.div
      ref={ref}
      initial="hidden"
      animate={inView ? "visible" : "hidden"}
      variants={cardVariants}
    >
      <SpotlightCard glowColor={feature.glow} className="h-full p-6">
        <div className="flex h-full flex-col">
          {/* Icon + metric */}
          <div className="mb-5 flex items-start justify-between">
            <motion.div
              className="flex h-12 w-12 items-center justify-center rounded-xl border border-foreground/15 bg-foreground/5"
              whileHover={{ rotate: 10, scale: 1.1 }}
              transition={{ type: "spring", stiffness: 400, damping: 18 }}
            >
              <Icon className={cn("h-5 w-5", feature.accentClass)} />
            </motion.div>
            <span className={cn("text-xs font-bold tracking-wide", feature.accentClass)}>
              {feature.metric}
            </span>
          </div>

          <h3 className="mb-3 text-lg font-bold tracking-tight">{feature.title}</h3>
          <p className="flex-1 text-sm leading-relaxed text-muted-foreground">
            {feature.description}
          </p>

          {/* Tags */}
          <div className="mt-5 flex flex-wrap gap-2 border-t border-foreground/8 pt-4">
            {feature.tags.map((tag) => (
              <span
                key={tag}
                className="rounded-full border border-foreground/10 bg-foreground/5 px-2.5 py-0.5 text-xs text-muted-foreground"
              >
                {tag}
              </span>
            ))}
          </div>
        </div>
      </SpotlightCard>
    </motion.div>
  );
}

// ─── Feature Grid Section ─────────────────────────────────────────────────────

function FeatureGridSection() {
  const ref = useRef<HTMLElement>(null);
  const inView = useInView(ref, { once: true, margin: "-8%" });

  return (
    <section ref={ref} className="relative z-10 py-16">
      <div className="mx-auto max-w-7xl px-6">
        <motion.div
          initial="hidden"
          animate={inView ? "visible" : "hidden"}
          variants={stagger}
          className="mb-14 text-center"
        >
          <motion.div variants={fadeUp} className="mb-4">
            <SectionLabel>Full Capability Stack</SectionLabel>
          </motion.div>
          <motion.h2
            variants={fadeUp}
            className="text-3xl font-bold tracking-tight sm:text-4xl"
          >
            Everything Serious Research Needs.{" "}
            <br className="hidden sm:block" />
            <span className="bg-gradient-to-r from-accent via-purple-400 to-primary bg-clip-text text-transparent">
              None of the Grind.
            </span>
          </motion.h2>
          <motion.p
            variants={blurReveal}
            className="mx-auto mt-4 max-w-xl text-muted-foreground"
          >
            Intrynsic brings intrinsic-value models, fundamentals, filings analysis, screening, and portfolio
            insight together in one workspace — the full research stack, in one place.
          </motion.p>
        </motion.div>

        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {features.map((feature, index) => (
            <FeatureCard key={feature.title} feature={feature} index={index} />
          ))}
        </div>
      </div>
    </section>
  );
}

// ─── Comparison Strip ─────────────────────────────────────────────────────────

function ComparisonStrip() {
  const ref = useRef<HTMLElement>(null);
  const inView = useInView(ref, { once: true, margin: "-8%" });

  const rows = [
    { label: "Intrinsic Value", era: "10+ models, weighted consensus", legacy: "One rule of thumb" },
    { label: "Fundamentals Depth", era: "10 years, every line item", legacy: "Last 1–2 years only" },
    { label: "Filings Analysis", era: "AI reads ARs & concalls", legacy: "Read 200 pages yourself" },
    { label: "Stock Coverage", era: "5,000+ NSE & BSE", legacy: "A handful you follow" },
    { label: "The 'Why'", era: "Transparent reasoning", legacy: "A number with no context" },
    { label: "Time to Insight", era: "Seconds", legacy: "A whole weekend" },
  ];

  return (
    <section ref={ref} className="relative z-10 py-16">
      <div className="mx-auto max-w-5xl px-6">
        <motion.div
          initial="hidden"
          animate={inView ? "visible" : "hidden"}
          variants={stagger}
          className="mb-10 text-center"
        >
          <motion.div variants={fadeUp} className="mb-4">
            <SectionLabel>Why Intrynsic</SectionLabel>
          </motion.div>
          <motion.h2 variants={fadeUp} className="text-3xl font-bold tracking-tight sm:text-4xl">
            Institutional Power.{" "}
            <span className="bg-gradient-to-r from-primary to-amber-400 bg-clip-text text-transparent">
              Zero Compromise.
            </span>
          </motion.h2>
        </motion.div>

        <motion.div
          initial="hidden"
          animate={inView ? "visible" : "hidden"}
          variants={stagger}
          className="overflow-hidden rounded-2xl border border-foreground/10 bg-foreground/[0.02] backdrop-blur-xl shadow-soft"
        >
          {/* Header */}
          <div className="grid grid-cols-3 border-b border-foreground/10 px-3 sm:px-6 py-3 text-xs font-semibold uppercase tracking-widest text-muted-foreground">
            <span>Capability</span>
            <span className="text-center text-primary">Intrynsic</span>
            <span className="text-right">Legacy Platforms</span>
          </div>

          {rows.map((row, i) => (
            <motion.div
              key={row.label}
              variants={fadeUp}
              className={cn(
                "grid grid-cols-3 items-center px-3 sm:px-6 py-4 text-sm",
                i < rows.length - 1 && "border-b border-foreground/6"
              )}
            >
              <span className="text-muted-foreground">{row.label}</span>
              <span className="text-center font-semibold text-primary">{row.era}</span>
              <span className="text-right text-muted-foreground/60 line-through">{row.legacy}</span>
            </motion.div>
          ))}
        </motion.div>
      </div>
    </section>
  );
}

// ─── CTA Section ──────────────────────────────────────────────────────────────

function CTASection() {
  const ref = useRef<HTMLElement>(null);
  const inView = useInView(ref, { once: true, margin: "-10%" });

  return (
    <section ref={ref} className="relative z-10 py-28">
      <div className="mx-auto max-w-4xl px-6 text-center">
        {/* Glowing ring decoration */}
        <div className="pointer-events-none absolute inset-x-0 top-1/2 -z-10 -translate-y-1/2 overflow-hidden">
          <div
            className="mx-auto h-[400px] w-[800px] rounded-full opacity-20"
            style={{
              background:
                "radial-gradient(ellipse, oklch(0.80 0.155 82 / 0.4) 0%, transparent 70%)",
              filter: "blur(60px)",
            }}
          />
        </div>

        <motion.div
          initial="hidden"
          animate={inView ? "visible" : "hidden"}
          variants={stagger}
        >
          <motion.div variants={fadeUp} className="mb-6">
            <SectionLabel>Get Early Access</SectionLabel>
          </motion.div>
          <motion.h2
            variants={fadeUp}
            className="mb-4 text-4xl font-bold tracking-tight sm:text-5xl"
          >
            The Edge You've Been{" "}
            <span className="bg-gradient-to-r from-primary to-amber-400 bg-clip-text text-transparent">
              Missing.
            </span>
          </motion.h2>
          <motion.p
            variants={blurReveal}
            className="mb-10 text-lg leading-relaxed text-muted-foreground"
          >
            Join a growing community of Indian investors who research with Intrynsic. No spreadsheets to
            wrangle, no 200-page reports to wade through — just clear, grounded analysis from day one.
          </motion.p>

          <motion.div
            variants={fadeUp}
            className="flex flex-col items-center gap-4 sm:flex-row sm:justify-center"
          >
            <motion.a
              href="/signup"
              whileHover={{ scale: 1.05 }}
              whileTap={{ scale: 0.96 }}
              className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-primary px-9 py-4 text-sm font-semibold text-primary-foreground shadow-xl shadow-primary/35 transition-shadow hover:shadow-primary/55 sm:w-auto"
            >
              <Sparkles className="h-4 w-4" />
              Start Free Trial
            </motion.a>
            <motion.a
              href="/how-it-works"
              whileHover={{ scale: 1.05 }}
              whileTap={{ scale: 0.96 }}
              className="inline-flex w-full items-center justify-center gap-2 rounded-xl border border-foreground/15 bg-foreground/5 px-9 py-4 text-sm font-semibold backdrop-blur-sm transition-colors hover:border-foreground/30 hover:bg-foreground/10 sm:w-auto"
            >
              How It Works
              <ArrowRight className="h-4 w-4" />
            </motion.a>
          </motion.div>

          {/* Social proof */}
          <motion.div
            variants={fadeUp}
            className="mt-10 flex flex-wrap items-center justify-center gap-6 text-xs text-muted-foreground"
          >
            {["No credit card required", "Cancel anytime", "Privacy-first", "Not investment advice"].map(
              (item) => (
                <span key={item} className="flex items-center gap-1.5">
                  <span className="inline-block h-1.5 w-1.5 rounded-full bg-primary" />
                  {item}
                </span>
              )
            )}
          </motion.div>
        </motion.div>
      </div>
    </section>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function FeaturesPage() {
  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <BackgroundOrbs />
      <Navigation />
      <HeroSection />
      <BentoSection />
      <FeatureGridSection />
      <ComparisonStrip />
      <CTASection />
      <Footer />
    </main>
  );
}
