"use client";

import React, { useRef, useState, useEffect } from "react";
import type { MouseEvent as ReactMouseEvent } from "react";
import {
  motion,
  AnimatePresence,
  useInView,
  useScroll,
  useTransform,
  type Variants,
} from "framer-motion";
import {
  CheckCircle2,
  XCircle,
  ArrowRight,
  Sparkles,
  Lock,
  Shield,
  Zap,
  Star,
  ChevronRight,
  Activity,
  Building2,
  Users,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Navigation, Footer } from "../page";

// ─── Variants ────────────────────────────────────────────────────────────────

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 28 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.65, ease: "easeOut" } },
};

const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.09, delayChildren: 0.05 } },
};

const popIn: Variants = {
  hidden: { opacity: 0, scale: 0.88 },
  visible: { opacity: 1, scale: 1, transition: { duration: 0.5, ease: "easeOut" } },
};

const featureItem: Variants = {
  hidden: { opacity: 0, x: -12 },
  visible: { opacity: 1, x: 0, transition: { duration: 0.4, ease: "easeOut" } },
};

// ─── Plan Data ────────────────────────────────────────────────────────────────

interface PlanFeature {
  text: string;
  included: boolean;
}

interface Plan {
  id: string;
  name: string;
  badge?: string;
  icon: React.ComponentType<{ className?: string }>;
  monthlyPrice: number | null;
  tagline: string;
  cta: string;
  ctaHref: string;
  isPro: boolean;
  accent: string;
  glow: string;
  borderGlow: string;
  features: PlanFeature[];
}

const PLANS: Plan[] = [
  {
    id: "free",
    name: "Free",
    icon: Activity,
    monthlyPrice: 0,
    tagline: "Explore Intrynsic — no card required.",
    cta: "Get Started Free",
    ctaHref: "/signup",
    isPro: false,
    accent: "text-foreground/70",
    glow: "rgba(255,255,255,0.04)",
    borderGlow: "rgba(255,255,255,0.12)",
    features: [
      { text: "Price & P/E charts — all NSE & BSE", included: true },
      { text: "5 stock analyses per day", included: true },
      { text: "Basic valuation (P/E · EV/EBITDA)", included: true },
      { text: "Macro overview dashboard", included: true },
      { text: "Watchlist", included: true },
      { text: "AI chat & portfolio intelligence", included: false },
      { text: "Full DCF valuation", included: false },
      { text: "Natural-language screener", included: false },
      { text: "Morning & evening briefs", included: false },
    ],
  },
  {
    id: "pro",
    name: "Pro",
    badge: "Most Popular",
    icon: Zap,
    monthlyPrice: 999,
    tagline: "Deep research for the serious investor.",
    cta: "Start Pro — free in beta",
    ctaHref: "/signup?plan=pro",
    isPro: true,
    accent: "text-amber-400",
    glow: "rgba(16,185,129,0.12)",
    borderGlow: "rgba(16,185,129,0.5)",
    features: [
      { text: "Everything in Free", included: true },
      { text: "Unlimited stock analyses", included: true },
      { text: "Full DCF · DDM · EV/EBITDA · P/B", included: true },
      { text: "Hyper-personalised AI chat", included: true },
      { text: "Natural-language screener", included: true },
      { text: "Analyst consensus estimates", included: true },
      { text: "Excel valuation workbook export", included: true },
      { text: "Morning & evening briefs", included: false },
      { text: "WhatsApp / email portfolio alerts", included: false },
    ],
  },
  {
    id: "max",
    name: "Max",
    icon: Building2,
    monthlyPrice: 1999,
    tagline: "Everything, plus briefs, alerts & deeper signals.",
    cta: "Start Max — free in beta",
    ctaHref: "/signup?plan=max",
    isPro: false,
    accent: "text-purple-400",
    glow: "rgba(139,92,246,0.08)",
    borderGlow: "rgba(139,92,246,0.35)",
    features: [
      { text: "Everything in Pro", included: true },
      { text: "Daily morning & evening briefs", included: true },
      { text: "WhatsApp & email portfolio alerts", included: true },
      { text: "AI earnings-call analysis", included: true },
      { text: "News sentiment signals", included: true },
      { text: "Macro risk scoring per holding", included: true },
      { text: "Broker integration", included: true },
      { text: "Priority support", included: true },
      { text: "Early access to new features", included: true },
    ],
  },
];

// ─── Animated Price Number ────────────────────────────────────────────────────

function AnimatedPrice({ value, annual }: { value: number | null; annual: boolean }) {
  const displayed = value === null ? null : annual ? Math.round(value * 0.8) : value;
  const [shown, setShown] = useState(displayed);

  useEffect(() => {
    if (displayed === null) { setShown(null); return; }
    if (shown === null) { setShown(displayed); return; }
    const start = shown;
    const end = displayed;
    const diff = end - start;
    const steps = 18;
    let i = 0;
    const id = setInterval(() => {
      i++;
      setShown(Math.round(start + diff * (i / steps)));
      if (i >= steps) clearInterval(id);
    }, 22);
    return () => clearInterval(id);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [displayed]);

  if (value === null) {
    return <span className="text-4xl font-extrabold tracking-tight text-foreground">Custom</span>;
  }
  if (value === 0) {
    return <span className="text-4xl font-extrabold tracking-tight text-foreground">Free</span>;
  }
  return (
    <span className="text-4xl font-extrabold tracking-tight text-foreground">
      ₹{shown?.toLocaleString("en-IN")}
    </span>
  );
}

// ─── 3-D Tilt Card Wrapper ────────────────────────────────────────────────────

function TiltCard({
  children,
  className,
  style,
}: {
  children: React.ReactNode;
  className?: string;
  style?: React.CSSProperties;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [tilt, setTilt] = useState({ x: 0, y: 0 });
  const [hovered, setHovered] = useState(false);

  function onMove(e: ReactMouseEvent<HTMLDivElement>) {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2;
    const cy = r.top + r.height / 2;
    const dx = (e.clientX - cx) / (r.width / 2);
    const dy = (e.clientY - cy) / (r.height / 2);
    setTilt({ x: dy * -6, y: dx * 6 });
  }

  return (
    <motion.div
      ref={ref}
      onMouseMove={onMove}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => { setTilt({ x: 0, y: 0 }); setHovered(false); }}
      animate={{ rotateX: tilt.x, rotateY: tilt.y, scale: hovered ? 1.02 : 1 }}
      transition={{ type: "spring", stiffness: 220, damping: 20 }}
      style={{ transformStyle: "preserve-3d", perspective: 1200, ...style }}
      className={className}
    >
      {children}
    </motion.div>
  );
}

// ─── Spinning border for Pro card ────────────────────────────────────────────

function SpinningBorder() {
  return (
    <div
      className="pointer-events-none absolute -inset-[1px] rounded-2xl"
      style={{
        background: "conic-gradient(from var(--angle, 0deg), transparent 70%, oklch(0.80 0.155 82) 85%, oklch(0.55 0.22 250) 90%, transparent 95%)",
        animation: "spin-border 3s linear infinite",
        WebkitMask: "linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)",
        WebkitMaskComposite: "xor",
        maskComposite: "exclude",
        padding: "1px",
      }}
    />
  );
}

// ─── Pricing Card ─────────────────────────────────────────────────────────────

function PricingCard({
  plan,
  annual,
  index,
}: {
  plan: Plan;
  annual: boolean;
  index: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-8% 0px" });
  const Icon = plan.icon;

  const cardVariants: Variants = {
    hidden: { opacity: 0, y: 48, scale: 0.96 },
    visible: {
      opacity: 1,
      y: 0,
      scale: plan.isPro ? 1.04 : 1,
      transition: { duration: 0.65, delay: index * 0.12, ease: "easeOut" },
    },
  };

  return (
    <div ref={ref} className={cn("relative", plan.isPro ? "z-10" : "z-0")}>
      <motion.div
        variants={cardVariants}
        initial="hidden"
        animate={inView ? "visible" : "hidden"}
      >
        <TiltCard className="relative h-full">
          {/* Spinning gradient border for Pro */}
          {plan.isPro && <SpinningBorder />}

          {/* Card body */}
          <div
            className={cn(
              "relative flex h-full flex-col rounded-2xl border p-8 backdrop-blur-2xl transition-all duration-500",
              plan.isPro
                ? "border-amber-500/30 bg-foreground/[0.06]"
                : "border-foreground/[0.08] bg-foreground/[0.03] hover:border-foreground/[0.15] hover:bg-foreground/[0.05]"
            )}
            style={{
              boxShadow: plan.isPro
                ? `0 0 60px ${plan.glow}, 0 0 120px rgba(16,185,129,0.06)`
                : "var(--shadow-card)",
            }}
          >
            {/* Most Popular badge */}
            {plan.badge && (
              <div className="absolute -top-3.5 left-1/2 -translate-x-1/2">
                <motion.div
                  initial={{ opacity: 0, y: -8, scale: 0.85 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  transition={{ delay: 0.5, duration: 0.4, ease: "easeOut" }}
                  className="flex items-center gap-1.5 rounded-full border border-amber-500/40 bg-amber-500/20 px-3 py-1 text-xs font-bold text-amber-300 backdrop-blur-md"
                  style={{ boxShadow: "0 0 16px rgba(16,185,129,0.4)" }}
                >
                  <Star className="h-3 w-3 fill-amber-300" />
                  {plan.badge}
                </motion.div>
              </div>
            )}

            {/* Header */}
            <div className="mb-6">
              <div className="mb-4 flex items-center gap-3">
                <div
                  className="flex h-9 w-9 items-center justify-center rounded-xl border border-foreground/10 bg-foreground/[0.06]"
                  style={{ boxShadow: plan.isPro ? "0 0 12px rgba(16,185,129,0.3)" : "none" }}
                >
                  <Icon className={cn("h-4 w-4", plan.accent)} />
                </div>
                <h3 className="text-lg font-bold text-foreground">{plan.name}</h3>
              </div>

              <div className="flex items-end gap-1.5 mb-1">
                <AnimatedPrice value={plan.monthlyPrice} annual={annual} />
                {plan.monthlyPrice !== null && plan.monthlyPrice !== 0 && (
                  <span className="mb-1.5 text-sm text-foreground/40">/mo at launch</span>
                )}
              </div>

              {plan.monthlyPrice !== null && plan.monthlyPrice !== 0 && (
                <span className="inline-flex items-center gap-1 rounded-full border border-primary/30 bg-primary/10 px-2.5 py-0.5 text-[11px] font-semibold text-primary">
                  <Sparkles className="h-3 w-3" /> Free during beta
                </span>
              )}

              {plan.monthlyPrice !== null && plan.monthlyPrice !== 0 && annual && (
                <AnimatePresence>
                  <motion.p
                    key="annual-note"
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: "auto" }}
                    exit={{ opacity: 0, height: 0 }}
                    className="text-xs text-amber-400/80"
                  >
                    Billed ₹{Math.round(plan.monthlyPrice * 0.8 * 12).toLocaleString("en-IN")}/yr — 2 months free
                  </motion.p>
                </AnimatePresence>
              )}

              <p className="mt-2 text-sm leading-relaxed text-foreground/45">{plan.tagline}</p>
            </div>

            {/* CTA */}
            <div className="mb-7">
              {plan.isPro ? (
                <motion.a
                  href={plan.ctaHref}
                  whileHover="hover"
                  className="group relative flex w-full items-center justify-center gap-2 overflow-hidden rounded-xl bg-primary px-5 py-3 text-sm font-bold text-primary-foreground"
                  style={{ boxShadow: "0 0 28px rgba(16,185,129,0.45)" }}
                >
                  <span>{plan.cta}</span>
                  <motion.span
                    variants={{ hover: { x: 4 } }}
                    transition={{ type: "spring", stiffness: 400, damping: 20 }}
                  >
                    <ArrowRight className="h-4 w-4" />
                  </motion.span>
                  {/* Shimmer sweep */}
                  <motion.div
                    className="pointer-events-none absolute inset-0 translate-x-[-100%] skew-x-[-20deg] bg-foreground/15"
                    variants={{ hover: { translateX: "200%" } }}
                    transition={{ duration: 0.45, ease: "easeInOut" }}
                  />
                </motion.a>
              ) : (
                <motion.a
                  href={plan.ctaHref}
                  whileHover={{ borderColor: plan.borderGlow }}
                  className="flex w-full items-center justify-center gap-2 rounded-xl border border-foreground/15 bg-transparent px-5 py-3 text-sm font-semibold text-foreground/80 transition-colors hover:bg-foreground/[0.04]"
                >
                  {plan.cta}
                  <ChevronRight className="h-4 w-4 opacity-60" />
                </motion.a>
              )}
            </div>

            {/* Divider */}
            <div className="mb-5 h-px bg-foreground/[0.06]" />

            {/* Feature list */}
            <motion.ul
              variants={stagger}
              initial="hidden"
              animate={inView ? "visible" : "hidden"}
              className="flex flex-1 flex-col gap-3"
            >
              {plan.features.map((f) => (
                <motion.li
                  key={f.text}
                  variants={featureItem}
                  className="flex items-start gap-3"
                >
                  {f.included ? (
                    <CheckCircle2
                      className={cn(
                        "mt-0.5 h-4 w-4 shrink-0",
                        plan.isPro ? "text-amber-400" : "text-foreground/50"
                      )}
                      style={plan.isPro ? { filter: "drop-shadow(0 0 4px rgba(16,185,129,0.6))" } : {}}
                    />
                  ) : (
                    <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-foreground/20" />
                  )}
                  <span
                    className={cn(
                      "text-sm",
                      f.included ? "text-foreground/75" : "text-foreground/25 line-through decoration-white/15"
                    )}
                  >
                    {f.text}
                  </span>
                </motion.li>
              ))}
            </motion.ul>
          </div>
        </TiltCard>
      </motion.div>
    </div>
  );
}

// ─── Billing Toggle ───────────────────────────────────────────────────────────

function BillingToggle({
  annual,
  onChange,
}: {
  annual: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <div className="flex items-center gap-4">
      <span
        className={cn("text-sm font-medium transition-colors", !annual ? "text-foreground" : "text-foreground/40")}
      >
        Monthly
      </span>

      <button
        onClick={() => onChange(!annual)}
        className="relative flex h-8 w-16 items-center rounded-full border border-foreground/10 bg-foreground/[0.06] p-1 backdrop-blur-md focus:outline-none"
        aria-label="Toggle billing period"
      >
        <motion.div
          layout
          layoutId="toggle-pill"
          transition={{ type: "spring", stiffness: 380, damping: 28 }}
          className={cn(
            "h-6 w-6 rounded-full shadow-md",
            annual ? "bg-amber-400" : "bg-foreground/60"
          )}
          style={annual ? { boxShadow: "0 0 10px rgba(16,185,129,0.7)" } : {}}
          animate={{ x: annual ? 32 : 0 }}
        />
      </button>

      <div className="flex items-center gap-2">
        <span
          className={cn("text-sm font-medium transition-colors", annual ? "text-foreground" : "text-foreground/40")}
        >
          Annual
        </span>
        <AnimatePresence>
          {annual && (
            <motion.span
              key="save"
              initial={{ opacity: 0, scale: 0.7, y: -4 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.7, y: -4 }}
              transition={{ type: "spring", stiffness: 400, damping: 22 }}
              className="rounded-full border border-amber-500/40 bg-amber-500/20 px-2.5 py-0.5 text-[11px] font-bold text-amber-300"
              style={{ boxShadow: "0 0 12px rgba(16,185,129,0.35)" }}
            >
              Save 20%
            </motion.span>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}

// ─── Trust Banner ─────────────────────────────────────────────────────────────

function TrustBanner() {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-5% 0px" });

  const providers = [
    { label: "Razorpay" },
    { label: "Visa" },
    { label: "Mastercard" },
    { label: "UPI" },
    { label: "Net Banking" },
  ];

  return (
    <motion.div
      ref={ref}
      initial={{ opacity: 0, y: 24 }}
      animate={inView ? { opacity: 1, y: 0 } : {}}
      transition={{ duration: 0.6, ease: "easeOut" }}
      className="mx-auto mt-14 max-w-3xl overflow-hidden rounded-2xl border border-foreground/[0.07] bg-foreground/[0.02] backdrop-blur-xl shadow-soft"
    >
      <div className="flex flex-col items-center gap-5 px-8 py-6 sm:flex-row sm:justify-between">
        {/* Encryption badge */}
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-amber-500/25 bg-amber-500/10">
            <Lock className="h-5 w-5 text-amber-400" />
          </div>
          <div>
            <p className="text-sm font-semibold text-foreground">Privacy-first by design</p>
            <p className="text-xs text-foreground/40">Your research and data stay yours</p>
          </div>
        </div>

        {/* Separator */}
        <div className="hidden h-10 w-px bg-foreground/[0.08] sm:block" />

        {/* Payment icons */}
        <div className="flex flex-col items-center gap-2 sm:items-end">
          <p className="text-[11px] font-medium uppercase tracking-widest text-foreground/30">
            Accepted payments
          </p>
          <div className="flex flex-wrap items-center gap-2.5">
            {providers.map((p) => (
              <span
                key={p.label}
                className="rounded-md border border-foreground/[0.09] bg-foreground/[0.04] px-2.5 py-1 text-[11px] font-semibold text-foreground/50"
              >
                {p.label}
              </span>
            ))}
          </div>
        </div>
      </div>
    </motion.div>
  );
}

// ─── FAQ Strip ────────────────────────────────────────────────────────────────

const FAQS = [
  { q: "Is it really free right now?", a: "Yes. While Intrynsic is in beta, every feature — including all Pro and Max capabilities — is free for everyone, with no card required. The prices shown are what each plan will cost once we exit beta and launch paid billing." },
  { q: "Will I be charged automatically when billing starts?", a: "No. Nothing is charged during the beta, and we won't quietly start billing you — when paid plans go live you'll be told first and can choose a plan then. There's no card on file to charge." },
  { q: "Can I switch plans at any time?", a: "Yes — once paid plans launch you can upgrade or downgrade anytime. If you upgrade mid-cycle, you're only charged the prorated difference; downgrades take effect at the next billing date." },
  { q: "Which stocks does Intrynsic cover?", a: "5,000+ NSE & BSE listed companies, with price history going back decades and a decade of fundamentals." },
  { q: "Is Intrynsic investment advice?", a: "No. Intrynsic is a research and analysis tool — its outputs are model estimates and starting points for your own due diligence, not investment advice." },
];

function FAQSection() {
  const [open, setOpen] = useState<number | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-8% 0px" });

  return (
    <section ref={ref} className="mx-auto max-w-3xl px-6 pb-28 pt-4">
      <motion.div
        initial="hidden"
        animate={inView ? "visible" : "hidden"}
        variants={stagger}
        className="flex flex-col gap-3"
      >
        <motion.h2 variants={fadeUp} className="mb-6 text-center text-2xl font-bold text-foreground">
          Frequently Asked Questions
        </motion.h2>
        {FAQS.map((faq, i) => (
          <motion.div
            key={faq.q}
            variants={fadeUp}
            className="overflow-hidden rounded-xl border border-foreground/[0.07] bg-foreground/[0.02] backdrop-blur-md shadow-soft"
          >
            <button
              onClick={() => setOpen(open === i ? null : i)}
              className="flex w-full items-center justify-between px-5 py-4 text-left"
            >
              <span className="text-sm font-medium text-foreground/85">{faq.q}</span>
              <motion.div
                animate={{ rotate: open === i ? 90 : 0 }}
                transition={{ duration: 0.2 }}
              >
                <ChevronRight className="h-4 w-4 text-foreground/40" />
              </motion.div>
            </button>
            <AnimatePresence initial={false}>
              {open === i && (
                <motion.div
                  key="content"
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  transition={{ duration: 0.28, ease: "easeInOut" }}
                  className="overflow-hidden"
                >
                  <p className="px-5 pb-4 text-sm leading-relaxed text-foreground/45">{faq.a}</p>
                </motion.div>
              )}
            </AnimatePresence>
          </motion.div>
        ))}
      </motion.div>
    </section>
  );
}

// ─── Background Orbs ─────────────────────────────────────────────────────────

function BackgroundOrbs() {
  const { scrollYProgress } = useScroll();
  const y1 = useTransform(scrollYProgress, [0, 1], [0, 160]);
  const y2 = useTransform(scrollYProgress, [0, 1], [0, -120]);

  return (
    <div className="pointer-events-none fixed inset-0 overflow-hidden" aria-hidden>
      <motion.div
        style={{ y: y1 }}
        className="absolute -top-32 left-1/3 h-[560px] w-[560px] rounded-full opacity-20"
        animate={{ scale: [1, 1.07, 1] }}
        transition={{ duration: 13, repeat: Infinity, ease: "easeInOut" }}
      >
        <div className="h-full w-full rounded-full bg-[radial-gradient(ellipse_at_center,oklch(0.72_0.19_160)_0%,transparent_70%)] blur-[90px]" />
      </motion.div>
      <motion.div
        style={{ y: y2 }}
        className="absolute right-0 top-1/4 h-[480px] w-[480px] rounded-full opacity-15"
        animate={{ scale: [1.06, 1, 1.06] }}
        transition={{ duration: 15, repeat: Infinity, ease: "easeInOut" }}
      >
        <div className="h-full w-full rounded-full bg-[radial-gradient(ellipse_at_center,oklch(0.55_0.22_250)_0%,transparent_70%)] blur-[90px]" />
      </motion.div>
    </div>
  );
}

// ─── Hero / Heading ───────────────────────────────────────────────────────────

function PricingHero({ annual, setAnnual }: { annual: boolean; setAnnual: (v: boolean) => void }) {
  return (
    <section className="flex flex-col items-center px-6 pb-12 pt-32 text-center">
      <motion.div
        initial="hidden"
        animate="visible"
        variants={stagger}
        className="flex flex-col items-center gap-5"
      >
        <motion.div
          variants={popIn}
          className="inline-flex items-center gap-2 rounded-full border border-primary/30 bg-primary/10 px-4 py-1.5 text-sm font-semibold text-primary backdrop-blur-md"
        >
          <Sparkles className="h-3.5 w-3.5" />
          Free during beta — every feature unlocked
        </motion.div>

        <motion.h1
          variants={fadeUp}
          className="max-w-3xl text-5xl font-extrabold tracking-tight text-foreground sm:text-6xl"
        >
          Transparent pricing.{" "}
          <span
            className="bg-clip-text text-transparent"
            style={{
              backgroundImage: "linear-gradient(135deg, oklch(0.80 0.155 82), oklch(0.55 0.22 250), oklch(0.80 0.155 82))",
              backgroundSize: "200% auto",
              animation: "shimmer 4s linear infinite",
            }}
          >
            Research-grade intelligence.
          </span>
        </motion.h1>

        <motion.p variants={fadeUp} className="max-w-xl text-lg text-foreground/45 leading-relaxed">
          While we&apos;re in beta, <span className="text-foreground/80 font-medium">everything is free</span> — all Pro and Max features unlocked, no card required. The prices below are what they&apos;ll cost once we launch.
        </motion.p>

        <motion.div variants={fadeUp}>
          <BillingToggle annual={annual} onChange={setAnnual} />
        </motion.div>
      </motion.div>

      <style>{`
        @keyframes shimmer {
          from { background-position: 0% center; }
          to { background-position: 200% center; }
        }
        @property --angle {
          syntax: '<angle>';
          initial-value: 0deg;
          inherits: false;
        }
        @keyframes spin-border {
          to { --angle: 360deg; }
        }
      `}</style>
    </section>
  );
}

// ─── Pricing Cards Section ────────────────────────────────────────────────────

function PricingSection({ annual }: { annual: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-5% 0px" });

  return (
    <section ref={ref} className="mx-auto max-w-6xl px-6 pb-10">
      <div className="grid gap-6 md:grid-cols-3 md:items-start">
        {PLANS.map((plan, i) => (
          <PricingCard key={plan.id} plan={plan} annual={annual} index={i} />
        ))}
      </div>

      <TrustBanner />
    </section>
  );
}

// ─── Social Proof Strip ───────────────────────────────────────────────────────

function SocialProof() {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-5% 0px" });

  const stats = [
    { icon: Users, value: "5,000+", label: "Stocks covered" },
    { icon: Shield, value: "NSE & BSE", label: "Exchanges" },
    { icon: Star, value: "10+", label: "Valuation models" },
    { icon: Zap, value: "10-Yr", label: "Fundamentals" },
  ];

  return (
    <motion.section
      ref={ref}
      initial={{ opacity: 0, y: 24 }}
      animate={inView ? { opacity: 1, y: 0 } : {}}
      transition={{ duration: 0.65, ease: "easeOut" }}
      className="mx-auto max-w-4xl px-6 pb-16 pt-4"
    >
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        {stats.map(({ icon: Icon, value, label }) => (
          <div
            key={label}
            className="flex flex-col items-center gap-1.5 rounded-2xl border border-foreground/[0.06] bg-foreground/[0.02] p-5 text-center backdrop-blur-md shadow-soft"
          >
            <Icon className="mb-1 h-4 w-4 text-primary" />
            <span className="text-2xl font-extrabold text-foreground">{value}</span>
            <span className="text-xs text-foreground/40">{label}</span>
          </div>
        ))}
      </div>
    </motion.section>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function PricingPage() {
  const [annual, setAnnual] = useState(false);

  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <BackgroundOrbs />
      <Navigation />
      <PricingHero annual={annual} setAnnual={setAnnual} />
      <PricingSection annual={annual} />
      <SocialProof />
      <FAQSection />
      <Footer />
    </main>
  );
}
