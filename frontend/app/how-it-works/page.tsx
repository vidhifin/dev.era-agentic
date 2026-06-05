"use client";

import React, { useRef, useState, useEffect } from "react";
import type { MouseEvent as ReactMouseEvent } from "react";
import {
  motion,
  useInView,
  useScroll,
  useTransform,
  useSpring,
  type Variants,
} from "framer-motion";
import {
  Globe,
  Brain,
  Zap,
  Rocket,
  ArrowRight,
  CheckCircle2,
  Database,
  Cpu,
  TrendingUp,
  Activity,
  ChevronRight,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Navigation, Footer } from "../page";

// ─── Variants ────────────────────────────────────────────────────────────────

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 32 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.7, ease: "easeOut" } },
};

const fadeLeft: Variants = {
  hidden: { opacity: 0, x: -48 },
  visible: { opacity: 1, x: 0, transition: { duration: 0.7, ease: "easeOut" } },
};

const fadeRight: Variants = {
  hidden: { opacity: 0, x: 48 },
  visible: { opacity: 1, x: 0, transition: { duration: 0.7, ease: "easeOut" } },
};

const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.12, delayChildren: 0.1 } },
};

const popIn: Variants = {
  hidden: { opacity: 0, scale: 0.85 },
  visible: { opacity: 1, scale: 1, transition: { duration: 0.55, ease: "easeOut" } },
};

// ─── Animated Micro-Visuals ───────────────────────────────────────────────────

function DataIngestionVisual() {
  const items = ["NSE Feed", "BSE Feed", "Reuters", "Bloomberg", "CNBC", "MoneyControl"];
  return (
    <div className="relative flex flex-col gap-2 p-1">
      {items.map((src, i) => (
        <motion.div
          key={src}
          className="flex items-center gap-2"
          initial={{ opacity: 0, x: -20 }}
          animate={{ opacity: [0, 1, 1, 0.4], x: 0 }}
          transition={{ duration: 2.4, delay: i * 0.28, repeat: Infinity, repeatDelay: 1.2 }}
        >
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 shadow-[0_0_6px_rgba(16,185,129,0.8)]" />
          <div className="h-[6px] rounded-full bg-foreground/10" style={{ width: `${55 + i * 12}px` }} />
          <span className="text-[10px] font-medium text-emerald-400/70">{src}</span>
        </motion.div>
      ))}
      <motion.div
        className="absolute right-0 top-1/2 -translate-y-1/2 text-[10px] text-emerald-300/60 font-mono"
        animate={{ opacity: [0.4, 1, 0.4] }}
        transition={{ duration: 2, repeat: Infinity }}
      >
        47 streams live
      </motion.div>
    </div>
  );
}

function NeuralVisual() {
  const nodes = [0, 1, 2, 3, 4];
  return (
    <div className="relative h-20 flex items-center justify-center">
      {nodes.map((n) => (
        <motion.div
          key={n}
          className="absolute h-3 w-3 rounded-full bg-purple-500"
          style={{
            left: `${n * 22 + 4}%`,
            top: n % 2 === 0 ? "20%" : "60%",
            boxShadow: "0 0 10px rgba(139,92,246,0.7)",
          }}
          animate={{ scale: [1, 1.4, 1], opacity: [0.6, 1, 0.6] }}
          transition={{ duration: 1.6, delay: n * 0.22, repeat: Infinity }}
        />
      ))}
      {nodes.slice(0, -1).map((n) => (
        <motion.div
          key={`line-${n}`}
          className="absolute h-px bg-gradient-to-r from-purple-500/60 to-purple-500/10"
          style={{
            left: `${n * 22 + 7}%`,
            width: "15%",
            top: n % 2 === 0 ? "calc(20% + 6px)" : "calc(60% + 6px)",
          }}
          animate={{ opacity: [0.2, 0.8, 0.2] }}
          transition={{ duration: 1.4, delay: n * 0.22, repeat: Infinity }}
        />
      ))}
      <motion.div
        className="absolute bottom-0 right-0 text-[10px] font-mono text-purple-300/60"
        animate={{ opacity: [0.4, 1, 0.4] }}
        transition={{ duration: 1.8, repeat: Infinity }}
      >
        inference: 2.1ms
      </motion.div>
    </div>
  );
}

function SignalVisual() {
  const bars = [40, 65, 30, 80, 55, 90, 45, 70, 85, 60];
  return (
    <div className="flex items-end gap-1.5 h-20 pt-2">
      {bars.map((h, i) => (
        <motion.div
          key={i}
          className={cn("flex-1 rounded-t", h > 70 ? "bg-blue-400" : "bg-blue-500/40")}
          style={{ boxShadow: h > 70 ? "0 0 8px rgba(59,130,246,0.5)" : "none" }}
          initial={{ scaleY: 0, originY: "bottom" }}
          animate={{ scaleY: 1 }}
          transition={{ duration: 0.6, delay: i * 0.07, ease: "easeOut" }}
        >
          <div style={{ height: `${h}%` }} />
        </motion.div>
      ))}
    </div>
  );
}

function ExecutionVisual() {
  const steps = [
    { label: "Order Received", ms: null },
    { label: "Route Optimised", ms: "1.1ms" },
    { label: "Dark Pool Check", ms: "0.8ms" },
    { label: "Fill @ ₹2,847.40", ms: null },
  ];
  return (
    <div className="relative flex flex-col gap-2.5">
      {steps.map(({ label, ms }, i) => (
        <motion.div
          key={label}
          className="flex items-center gap-3"
          initial={{ opacity: 0, x: 16 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.5, delay: i * 0.45, repeat: Infinity, repeatDelay: 2.5 }}
        >
          <motion.div
            className="h-5 w-5 rounded-full flex items-center justify-center"
            style={{
              background: i === 3 ? "rgba(245,158,11,0.25)" : "rgba(245,158,11,0.1)",
              border: "1px solid rgba(245,158,11,0.35)",
            }}
            animate={
              i === 3
                ? {
                    boxShadow: [
                      "0 0 0 rgba(245,158,11,0)",
                      "0 0 12px rgba(245,158,11,0.6)",
                      "0 0 0 rgba(245,158,11,0)",
                    ],
                  }
                : {}
            }
            transition={{ duration: 1.2, repeat: Infinity, delay: 1.8 }}
          >
            <CheckCircle2 className="h-3 w-3 text-amber-400" />
          </motion.div>
          <span className={cn("text-[11px] font-medium", i === 3 ? "text-amber-300" : "text-foreground/50")}>
            {label}
          </span>
          {ms && (
            <motion.span
              className="text-[10px] font-mono text-foreground/30"
              animate={{ opacity: [0, 1, 0] }}
              transition={{ duration: 0.8, delay: i * 0.45 + 0.3, repeat: Infinity, repeatDelay: 3 }}
            >
              {ms}
            </motion.span>
          )}
        </motion.div>
      ))}
    </div>
  );
}

// ─── Steps Data ───────────────────────────────────────────────────────────────

type ColorKey = "emerald" | "purple" | "blue" | "amber";

interface Step {
  index: number;
  label: string;
  title: string;
  description: string;
  color: ColorKey;
  glow: string;
  border: string;
  icon: React.ComponentType<{ className?: string }>;
  chips: string[];
  Visual: React.ComponentType;
}

const STEPS: Step[] = [
  {
    index: 1,
    label: "Data Ingestion",
    title: "Connect to the pulse of global markets",
    description:
      "ERA AI establishes persistent, low-latency connections to 47 broker APIs, 12 exchange feeds, and a 360-source news mesh. Every tick, headline, and order-book update flows into a distributed ingestion layer that normalises and timestamps data with microsecond precision — before your next blink.",
    color: "emerald",
    glow: "rgba(16,185,129,0.18)",
    border: "rgba(16,185,129,0.35)",
    icon: Globe,
    chips: ["47 Broker APIs", "12 Exchange Feeds", "360 News Sources", "Sub-ms Latency"],
    Visual: DataIngestionVisual,
  },
  {
    index: 2,
    label: "Neural Processing",
    title: "An AI that thinks in market language",
    description:
      "Four specialised transformer models run in parallel: FinBERT for earnings call sentiment, a proprietary LSTM for price-pattern recognition, a macro-factor encoder, and a cross-asset correlation engine. Each inference cycle distils terabytes of market memory into a single probability distribution — the likelihood of the next meaningful move.",
    color: "purple",
    glow: "rgba(139,92,246,0.18)",
    border: "rgba(139,92,246,0.35)",
    icon: Brain,
    chips: ["FinBERT Sentiment", "LSTM Patterns", "Macro Encoder", "Cross-Asset NLP"],
    Visual: NeuralVisual,
  },
  {
    index: 3,
    label: "Signal Generation",
    title: "Actionable trade setups, not noise",
    description:
      "Raw model outputs are fused through an ensemble arbitrator that weights signals by their rolling Sharpe contribution. Every setup is automatically back-tested against 10 years of live-traded data, stress-tested against 2008, 2020, and 2022 regimes, and assigned a confidence score before it ever reaches your dashboard.",
    color: "blue",
    glow: "rgba(59,130,246,0.18)",
    border: "rgba(59,130,246,0.35)",
    icon: Zap,
    chips: ["Ensemble Arbitration", "10-Year Backtest", "Regime Stress-Test", "Kelly Sizing"],
    Visual: SignalVisual,
  },
  {
    index: 4,
    label: "Automated Execution",
    title: "Institutional-grade fills, zero slippage drama",
    description:
      "Approved signals are routed through an adaptive smart-order router that fragments large orders across dark pools and lit venues, selects the optimal time-slice window, and monitors real-time fill quality. Average execution latency is 4.2 ms. Post-trade analytics close the loop — every fill feeds back into signal calibration.",
    color: "amber",
    glow: "rgba(245,158,11,0.18)",
    border: "rgba(245,158,11,0.35)",
    icon: Rocket,
    chips: ["Smart Order Router", "Dark Pool Access", "4.2 ms Latency", "Post-Trade Loop"],
    Visual: ExecutionVisual,
  },
];

// ─── Color Map ────────────────────────────────────────────────────────────────

const colorMap: Record<ColorKey, { chip: string; border: string; iconBg: string; iconText: string; numText: string }> = {
  emerald: {
    chip: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
    border: "hover:border-emerald-500/50",
    iconBg: "bg-emerald-500/15",
    iconText: "text-emerald-400",
    numText: "text-emerald-500/40",
  },
  purple: {
    chip: "bg-purple-500/15 text-purple-300 border-purple-500/30",
    border: "hover:border-purple-500/50",
    iconBg: "bg-purple-500/15",
    iconText: "text-purple-400",
    numText: "text-purple-500/40",
  },
  blue: {
    chip: "bg-blue-500/15 text-blue-300 border-blue-500/30",
    border: "hover:border-blue-500/50",
    iconBg: "bg-blue-500/15",
    iconText: "text-blue-400",
    numText: "text-blue-500/40",
  },
  amber: {
    chip: "bg-amber-500/15 text-amber-300 border-amber-500/30",
    border: "hover:border-amber-500/50",
    iconBg: "bg-amber-500/15",
    iconText: "text-amber-400",
    numText: "text-amber-500/40",
  },
};

// ─── Background Orbs ─────────────────────────────────────────────────────────

function BackgroundOrbs() {
  const { scrollYProgress } = useScroll();
  const y1 = useTransform(scrollYProgress, [0, 1], [0, 200]);
  const y2 = useTransform(scrollYProgress, [0, 1], [0, -160]);

  return (
    <div className="pointer-events-none fixed inset-0 overflow-hidden" aria-hidden>
      <motion.div
        style={{ y: y1 }}
        className="absolute -top-40 left-1/4 h-[600px] w-[600px] rounded-full opacity-25"
        animate={{ scale: [1, 1.08, 1] }}
        transition={{ duration: 12, repeat: Infinity, ease: "easeInOut" }}
      >
        <div className="h-full w-full rounded-full bg-[radial-gradient(ellipse_at_center,oklch(0.55_0.22_250)_0%,transparent_70%)] blur-[80px]" />
      </motion.div>
      <motion.div
        style={{ y: y2 }}
        className="absolute top-1/3 right-0 h-[500px] w-[500px] rounded-full opacity-20"
        animate={{ scale: [1.08, 1, 1.08] }}
        transition={{ duration: 14, repeat: Infinity, ease: "easeInOut" }}
      >
        <div className="h-full w-full rounded-full bg-[radial-gradient(ellipse_at_center,oklch(0.72_0.19_160)_0%,transparent_70%)] blur-[80px]" />
      </motion.div>
      <motion.div
        className="absolute bottom-1/4 left-0 h-[400px] w-[400px] rounded-full opacity-15"
        animate={{ scale: [1, 1.12, 1], x: [0, 20, 0] }}
        transition={{ duration: 16, repeat: Infinity, ease: "easeInOut" }}
      >
        <div className="h-full w-full rounded-full bg-[radial-gradient(ellipse_at_center,oklch(0.65_0.22_15)_0%,transparent_70%)] blur-[80px]" />
      </motion.div>
    </div>
  );
}

// ─── Hero ─────────────────────────────────────────────────────────────────────

function HeroSection() {
  return (
    <section className="relative flex flex-col items-center justify-center px-6 pb-16 pt-32 text-center">
      <style>{`
        @keyframes shimmer {
          from { background-position: 0% center; }
          to { background-position: 200% center; }
        }
      `}</style>

      <motion.div
        initial="hidden"
        animate="visible"
        variants={stagger}
        className="flex flex-col items-center gap-5"
      >
        <motion.div
          variants={popIn}
          className="inline-flex items-center gap-2 rounded-full border border-foreground/10 bg-foreground/[0.04] px-4 py-1.5 text-sm text-foreground/60 backdrop-blur-md"
        >
          <Activity className="h-3.5 w-3.5 text-emerald-400" />
          Institutional infrastructure, retail access
        </motion.div>

        <motion.h1
          variants={fadeUp}
          className="max-w-4xl text-5xl font-extrabold tracking-tight text-foreground sm:text-6xl lg:text-7xl"
        >
          The Engine{" "}
          <span
            className="bg-clip-text text-transparent"
            style={{
              backgroundImage:
                "linear-gradient(135deg, oklch(0.72 0.19 160), oklch(0.55 0.22 250), oklch(0.72 0.19 160))",
              backgroundSize: "200% auto",
              animation: "shimmer 4s linear infinite",
            }}
          >
            Behind the Edge
          </span>
        </motion.h1>

        <motion.p variants={fadeUp} className="max-w-2xl text-lg text-foreground/50 leading-relaxed">
          Four stages. Zero compromise. From raw market data to executed trade in under 7 milliseconds
          — here&apos;s how ERA AI processes the signal the rest of the market misses.
        </motion.p>

        <motion.div
          variants={fadeUp}
          className="flex flex-wrap items-center justify-center gap-8 pt-4"
        >
          {[
            { icon: Database, label: "10TB/day", sub: "data ingested" },
            { icon: Cpu, label: "2.1ms", sub: "neural inference" },
            { icon: TrendingUp, label: "73.4%", sub: "signal accuracy" },
            { icon: Zap, label: "4.2ms", sub: "avg execution" },
          ].map(({ icon: Icon, label, sub }) => (
            <div key={sub} className="flex flex-col items-center gap-1">
              <div className="flex items-center gap-1.5 text-foreground">
                <Icon className="h-4 w-4 text-primary" />
                <span className="text-xl font-bold">{label}</span>
              </div>
              <span className="text-xs text-foreground/40">{sub}</span>
            </div>
          ))}
        </motion.div>
      </motion.div>
    </section>
  );
}

// ─── Timeline Line ────────────────────────────────────────────────────────────

function TimelineLine({ progress }: { progress: ReturnType<typeof useSpring> }) {
  const height = useTransform(progress, [0, 1], ["0%", "100%"]);
  return (
    <div className="absolute left-1/2 top-0 hidden h-full w-px -translate-x-1/2 lg:block">
      <div className="absolute inset-0 bg-foreground/[0.06]" />
      <motion.div
        style={{ height, originY: 0 }}
        className="absolute left-0 right-0 top-0 bg-gradient-to-b from-emerald-400 via-purple-500 to-amber-400"
      />
      <motion.div
        style={{ height, originY: 0 }}
        className="absolute left-0 right-0 top-0 bg-gradient-to-b from-emerald-400 via-purple-500 to-amber-400 blur-sm opacity-60"
      />
    </div>
  );
}

// ─── Step Card ────────────────────────────────────────────────────────────────

function StepCard({
  step,
  idx,
  isActive,
}: {
  step: Step;
  idx: number;
  isActive: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-15% 0px" });
  const [hovered, setHovered] = useState(false);
  const [pos, setPos] = useState({ x: 0, y: 0 });

  const isLeft = idx % 2 === 0;
  const slideVariant = isLeft ? fadeLeft : fadeRight;
  const c = colorMap[step.color];
  const Icon = step.icon;
  const { Visual } = step;

  function onMouseMove(e: ReactMouseEvent<HTMLDivElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    setPos({ x: e.clientX - r.left, y: e.clientY - r.top });
  }

  return (
    <div
      ref={ref}
      className={cn(
        "relative flex w-full items-start gap-0 lg:gap-12",
        isLeft ? "lg:flex-row" : "lg:flex-row-reverse"
      )}
    >
      {/* Dot on timeline */}
      <div className="absolute left-1/2 top-8 z-10 hidden -translate-x-1/2 lg:block">
        <motion.div
          animate={
            isActive
              ? {
                  scale: [1, 1.3, 1],
                  boxShadow: [
                    `0 0 0 0 ${step.glow}`,
                    `0 0 0 12px ${step.glow}`,
                    `0 0 0 0 ${step.glow}`,
                  ],
                }
              : {}
          }
          transition={{ duration: 1.6, repeat: isActive ? Infinity : 0 }}
          className="h-4 w-4 rounded-full border-2 bg-background"
          style={{ borderColor: isActive ? step.border : "rgba(255,255,255,0.15)" }}
        />
      </div>

      {/* Card */}
      <motion.div
        variants={slideVariant}
        initial="hidden"
        animate={inView ? "visible" : "hidden"}
        className="w-full lg:w-[calc(50%-2rem)]"
      >
        <motion.div
          onMouseMove={onMouseMove}
          onMouseEnter={() => setHovered(true)}
          onMouseLeave={() => setHovered(false)}
          whileHover={{ scale: 1.018 }}
          transition={{ type: "spring", stiffness: 260, damping: 24 }}
          className={cn(
            "group relative overflow-hidden rounded-2xl border border-foreground/[0.08] bg-foreground/[0.03] p-7 backdrop-blur-xl transition-all duration-500",
            c.border
          )}
          style={{ boxShadow: hovered ? `0 0 40px ${step.glow}` : "var(--shadow-card)" }}
        >
          {/* Spotlight */}
          <div
            className="pointer-events-none absolute inset-0 rounded-2xl transition-opacity duration-300"
            style={{
              opacity: hovered ? 1 : 0,
              background: `radial-gradient(480px circle at ${pos.x}px ${pos.y}px, ${step.glow}, transparent 50%)`,
            }}
          />

          <div className="relative z-10 flex flex-col gap-5">
            {/* Header row */}
            <div className="flex items-start justify-between">
              <div className="flex items-center gap-3">
                <div className={cn("flex h-10 w-10 items-center justify-center rounded-xl", c.iconBg)}>
                  <Icon className={cn("h-5 w-5", c.iconText)} />
                </div>
                <span className={cn("rounded-full border px-2.5 py-0.5 text-xs font-semibold", c.chip)}>
                  {step.label}
                </span>
              </div>
              <span className={cn("select-none text-4xl font-black", c.numText)}>0{step.index}</span>
            </div>

            {/* Title + description */}
            <div>
              <h3 className="mb-2 text-xl font-bold leading-snug text-foreground">{step.title}</h3>
              <p className="text-sm leading-relaxed text-foreground/50">{step.description}</p>
            </div>

            {/* Animated visual */}
            <div className="min-h-[88px] rounded-xl border border-foreground/[0.06] bg-foreground/[0.03] p-4">
              <Visual />
            </div>

            {/* Chips */}
            <div className="flex flex-wrap gap-2">
              {step.chips.map((chip) => (
                <span
                  key={chip}
                  className={cn("rounded-full border px-2.5 py-0.5 text-[11px] font-medium", c.chip)}
                >
                  {chip}
                </span>
              ))}
            </div>
          </div>
        </motion.div>
      </motion.div>

      {/* Empty spacer for other half on desktop */}
      <div className="hidden lg:block lg:w-[calc(50%-2rem)]" />
    </div>
  );
}

// ─── Timeline Section ─────────────────────────────────────────────────────────

function TimelineSection() {
  const containerRef = useRef<HTMLDivElement>(null);
  const { scrollYProgress } = useScroll({
    target: containerRef,
    offset: ["start 80%", "end 20%"],
  });
  const smoothProgress = useSpring(scrollYProgress, { stiffness: 60, damping: 22 });
  const [activeStep, setActiveStep] = useState(-1);

  useEffect(() => {
    const unsub = smoothProgress.on("change", (v) => {
      setActiveStep(Math.floor(v * STEPS.length));
    });
    return unsub;
  }, [smoothProgress]);

  return (
    <section ref={containerRef} className="relative mx-auto max-w-6xl px-6 pb-24 pt-8">
      <TimelineLine progress={smoothProgress} />
      <div className="flex flex-col gap-20">
        {STEPS.map((step, idx) => (
          <StepCard key={step.index} step={step} idx={idx} isActive={activeStep === idx} />
        ))}
      </div>
    </section>
  );
}

// ─── Comparison Strip ─────────────────────────────────────────────────────────

function ComparisonStrip() {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-10% 0px" });

  const rows = [
    { metric: "Execution Latency", era: "4.2 ms", legacy: "350–800 ms" },
    { metric: "Data Sources", era: "360+ live", legacy: "3–5 delayed" },
    { metric: "Signal Accuracy (1yr)", era: "73.4%", legacy: "51.2%" },
    { metric: "AI Model Inference", era: "On-premises, 2.1ms", legacy: "Cloud API, 200ms+" },
    { metric: "Order Routing", era: "Adaptive SOR + Dark Pool", legacy: "Market order, single venue" },
  ];

  return (
    <section ref={ref} className="mx-auto max-w-5xl px-6 pb-24">
      <motion.div initial="hidden" animate={inView ? "visible" : "hidden"} variants={stagger}>
        <motion.div variants={fadeUp} className="mb-10 text-center">
          <h2 className="mb-3 text-3xl font-bold text-foreground">ERA AI vs Legacy Platforms</h2>
          <p className="mx-auto max-w-lg text-sm text-foreground/40">The gap isn&apos;t incremental. It&apos;s structural.</p>
        </motion.div>

        <motion.div
          variants={fadeUp}
          className="overflow-hidden rounded-2xl border border-foreground/[0.08] bg-foreground/[0.02] backdrop-blur-xl shadow-soft"
        >
          <div className="grid grid-cols-3 border-b border-foreground/[0.08] bg-foreground/[0.04] px-6 py-3 text-xs font-semibold uppercase tracking-widest text-foreground/40">
            <span>Metric</span>
            <span className="text-emerald-400">ERA AI</span>
            <span>Legacy</span>
          </div>
          {rows.map((row, i) => (
            <motion.div
              key={row.metric}
              variants={fadeUp}
              className={cn(
                "grid grid-cols-3 items-center gap-4 px-6 py-4 text-sm",
                i % 2 === 0 ? "bg-transparent" : "bg-foreground/[0.015]"
              )}
            >
              <span className="font-medium text-foreground/60">{row.metric}</span>
              <span className="font-semibold text-emerald-400">{row.era}</span>
              <span className="text-foreground/30 line-through">{row.legacy}</span>
            </motion.div>
          ))}
        </motion.div>
      </motion.div>
    </section>
  );
}

// ─── CTA Section ──────────────────────────────────────────────────────────────

function CTASection() {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-10% 0px" });

  return (
    <section ref={ref} className="mx-auto max-w-4xl px-6 pb-32">
      <motion.div
        initial={{ opacity: 0, y: 48, scale: 0.97 }}
        animate={inView ? { opacity: 1, y: 0, scale: 1 } : {}}
        transition={{ duration: 0.8, ease: "easeOut" }}
        className="relative overflow-hidden rounded-3xl border border-foreground/[0.1] bg-foreground/[0.03] p-12 text-center backdrop-blur-2xl"
        style={{ boxShadow: "0 0 80px rgba(16,185,129,0.1), 0 0 120px rgba(139,92,246,0.08)" }}
      >
        <div className="pointer-events-none absolute -left-16 -top-16 h-64 w-64 rounded-full bg-emerald-500/10 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-16 -right-16 h-64 w-64 rounded-full bg-purple-500/10 blur-3xl" />

        <div className="relative z-10 flex flex-col items-center gap-7">
          <div className="flex h-14 w-14 items-center justify-center rounded-2xl border border-emerald-500/30 bg-emerald-500/10">
            <Rocket className="h-6 w-6 text-emerald-400" />
          </div>

          <div>
            <h2 className="mb-3 text-4xl font-extrabold tracking-tight text-foreground sm:text-5xl">
              Ready to trade with an{" "}
              <span
                className="bg-clip-text text-transparent"
                style={{
                  backgroundImage:
                    "linear-gradient(135deg, oklch(0.72 0.19 160), oklch(0.55 0.22 250))",
                }}
              >
                institutional edge?
              </span>
            </h2>
            <p className="mx-auto max-w-xl text-lg text-foreground/45">
              Join 3,400+ traders who activated ERA AI in under 5 minutes. The engine is waiting.
            </p>
          </div>

          <div className="flex flex-wrap items-center justify-center gap-4">
            <motion.a
              href="/signup"
              whileHover={{ scale: 1.04 }}
              whileTap={{ scale: 0.97 }}
              className="inline-flex items-center gap-2 rounded-xl bg-primary px-7 py-3.5 text-sm font-bold text-primary-foreground transition-all"
              style={{ boxShadow: "0 0 24px rgba(16,185,129,0.4)" }}
            >
              Start Free Trial
              <ArrowRight className="h-4 w-4" />
            </motion.a>
            <motion.a
              href="/features"
              whileHover={{ scale: 1.04 }}
              whileTap={{ scale: 0.97 }}
              className="inline-flex items-center gap-2 rounded-xl border border-foreground/10 bg-foreground/[0.05] px-7 py-3.5 text-sm font-semibold text-foreground/80 backdrop-blur-md transition-all hover:border-foreground/20"
            >
              Explore Features
              <ChevronRight className="h-4 w-4" />
            </motion.a>
          </div>

          <div className="flex flex-wrap items-center justify-center gap-6 pt-2 text-xs text-foreground/30">
            {["No credit card required", "14-day free trial", "Cancel anytime", "SEBI compliant"].map(
              (t) => (
                <span key={t} className="flex items-center gap-1.5">
                  <CheckCircle2 className="h-3 w-3 text-emerald-500/60" />
                  {t}
                </span>
              )
            )}
          </div>
        </div>
      </motion.div>
    </section>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function HowItWorksPage() {
  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <BackgroundOrbs />
      <Navigation />
      <HeroSection />
      <TimelineSection />
      <ComparisonStrip />
      <CTASection />
      <Footer />
    </main>
  );
}
