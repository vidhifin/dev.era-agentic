"use client";

import { useState, useRef, useEffect } from "react";
import {
  motion,
  AnimatePresence,
  useInView,
  type Variants,
} from "framer-motion";
import {
  Brain,
  ShieldCheck,
  CreditCard,
  Code2,
  ArrowRight,
  HelpCircle,
  Sparkles,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Navigation, Footer } from "../page";

// ─── Animation variants ────────────────────────────────────────────────────

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 24 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.6, ease: "easeOut" } },
};

const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.07, delayChildren: 0.05 } },
};

// ─── FAQ content ───────────────────────────────────────────────────────────

interface QA {
  q: string;
  a: string;
}

interface Category {
  id: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  blurb: string;
  items: QA[];
}

const CATEGORIES: Category[] = [
  {
    id: "platform-ai",
    label: "Platform & AI",
    icon: Brain,
    blurb: "How the engine thinks, scores, and acts.",
    items: [
      {
        q: "How does ERA AI actually generate trade signals?",
        a: "Four specialised models run in parallel — a FinBERT-based sentiment engine, a proprietary LSTM for price-pattern recognition, a macro-factor encoder, and a cross-asset correlation model. Their outputs are fused by an ensemble arbitrator that weights each signal by its rolling Sharpe contribution, so you receive a single confidence-scored setup rather than four conflicting opinions.",
      },
      {
        q: "What is the real-world accuracy of the signals?",
        a: "Over the trailing 12 months, our directional signals carried a 73.4% hit-rate across NSE large- and mid-caps, measured on live-traded data — not curve-fitted backtests. Every signal ships with its own confidence band, and we publish monthly performance attribution so you can audit the engine rather than take our word for it.",
      },
      {
        q: "Which assets and exchanges are covered?",
        a: "5,200+ instruments spanning NSE & BSE equities, index and stock F&O, ETFs, and MCX commodities. International indices and US equities are on the near-term roadmap. Real-time depth is available on Pro and Institutional tiers; the free tier uses 15-minute delayed data.",
      },
      {
        q: "Can I back-test or customise the strategies?",
        a: "Yes. Pro users get a back-testing engine with 10 years of history and regime stress-tests against the 2008, 2020, and 2022 drawdowns. Institutional clients can train custom model variants on their own factor universe and risk constraints.",
      },
      {
        q: "Does ERA AI execute trades on my behalf?",
        a: "Only if you opt in. Approved signals can be routed through your connected broker via our adaptive smart-order router (paper or live). ERA never initiates a trade you haven't authorised, and you can revoke execution permissions instantly from your dashboard.",
      },
    ],
  },
  {
    id: "data-security",
    label: "Data & Security",
    icon: ShieldCheck,
    blurb: "Where data comes from and how it stays safe.",
    items: [
      {
        q: "Where does ERA AI source its market data?",
        a: "Directly from exchange feeds (NSE, BSE, MCX) plus a 360-source news and filings mesh covering Screener.in fundamentals, regulatory disclosures, and curated financial media. Every datapoint is normalised and timestamped to the microsecond on ingestion.",
      },
      {
        q: "How is my data and account protected?",
        a: "All traffic is secured with bank-grade 256-bit TLS encryption, secrets are encrypted at rest, and broker credentials are stored as scoped OAuth tokens — never raw passwords. We enforce least-privilege access internally and run continuous monitoring on every authentication event.",
      },
      {
        q: "Is ERA AI compliant with Indian regulations?",
        a: "ERA AI operates as an analytics and decision-support platform aligned with SEBI's framework for research and advisory tooling. We do not pool client funds, and all execution happens through your own SEBI-registered broker relationship.",
      },
      {
        q: "Do you ever hold or touch my money?",
        a: "No. ERA AI connects to your broker through a read-and-route API layer. Funds remain in your demat and trading accounts at all times — we can place orders you approve, but we can never withdraw or transfer capital.",
      },
      {
        q: "What happens to my data if I cancel?",
        a: "You can export your full history at any time. On cancellation, personal and portfolio data is purged from active systems within 30 days, and broker tokens are revoked immediately on disconnect.",
      },
    ],
  },
  {
    id: "pricing-billing",
    label: "Pricing & Billing",
    icon: CreditCard,
    blurb: "Plans, trials, and everything money.",
    items: [
      {
        q: "Is there a free trial?",
        a: "Yes — Pro comes with a 14-day free trial and no credit card required to start. You get the full real-time signal feed, screener, and back-testing engine so you can evaluate the edge before paying a rupee.",
      },
      {
        q: "Can I change plans at any time?",
        a: "Upgrade or downgrade whenever you like. Changes take effect immediately and we apply prorated credit automatically — you only ever pay for what you use.",
      },
      {
        q: "What payment methods do you accept?",
        a: "All major UPI apps, Visa and Mastercard credit/debit cards, net banking, and Razorpay. Annual plans can also be invoiced for institutional accounts.",
      },
      {
        q: "Do you offer refunds?",
        a: "If ERA AI isn't right for you, cancel within the first 14 days of a paid plan for a full refund — no forms, no friction. After that, you can cancel anytime and retain access through the end of your billing cycle.",
      },
    ],
  },
  {
    id: "institutional-api",
    label: "Institutional API",
    icon: Code2,
    blurb: "Infrastructure for funds and desks.",
    items: [
      {
        q: "What does the Institutional API include?",
        a: "Programmatic access to signals, screeners, fundamentals, and execution via REST and WebSocket, plus FIX protocol connectivity for low-latency order flow. It also unlocks custom model training, white-label reporting, and multi-desk seat management.",
      },
      {
        q: "Do you support the FIX protocol?",
        a: "Yes. Institutional clients can connect over FIX 4.4/5.0 for order routing and market data, alongside our REST/WebSocket APIs. Dedicated session credentials and a sandbox environment are provisioned during onboarding.",
      },
      {
        q: "What are the rate limits and uptime guarantees?",
        a: "Institutional keys carry substantially higher rate limits than retail tiers and are backed by a 99.97% uptime SLA with 24/7 priority support. Custom limits can be negotiated for high-frequency workloads.",
      },
      {
        q: "Can we white-label ERA for our own desk?",
        a: "Absolutely. We offer white-label analytics reports and embeddable components so you can present ERA's intelligence under your own brand, with optional on-premises deployment for firms with strict data-residency requirements.",
      },
    ],
  },
];

// ─── +/− icon with elastic spring ───────────────────────────────────────────

function PlusMinus({ open }: { open: boolean }) {
  return (
    <span className="relative block h-4 w-4">
      {/* horizontal bar — always present */}
      <span className="absolute left-0 top-1/2 h-[1.5px] w-4 -translate-y-1/2 rounded-full bg-current" />
      {/* vertical bar — rotates out & fades to become a minus */}
      <motion.span
        className="absolute left-1/2 top-0 h-4 w-[1.5px] -translate-x-1/2 rounded-full bg-current"
        animate={{ rotate: open ? 90 : 0, opacity: open ? 0 : 1 }}
        transition={{ type: "spring", stiffness: 420, damping: 14 }}
      />
    </span>
  );
}

// ─── Accordion item ──────────────────────────────────────────────────────────

function AccordionItem({ item }: { item: QA }) {
  const [open, setOpen] = useState(false);

  return (
    <motion.div variants={fadeUp} className="border-b border-border/60">
      <button
        onClick={() => setOpen((o) => !o)}
        className="group flex w-full items-center justify-between gap-5 rounded-lg px-3 py-5 text-left transition-colors duration-200 hover:bg-[var(--overlay-hover)]"
        aria-expanded={open}
      >
        <span
          className={cn(
            "text-[15px] font-medium leading-snug transition-transform duration-200 group-hover:translate-x-0.5",
            open ? "text-primary" : "text-foreground"
          )}
        >
          {item.q}
        </span>
        <span className="shrink-0 text-muted-foreground transition-all duration-200 group-hover:translate-x-0.5 group-hover:text-foreground">
          <PlusMinus open={open} />
        </span>
      </button>

      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            key="content"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.36, ease: "easeInOut" }}
            className="overflow-hidden"
          >
            <p className="px-3 pb-6 pr-12 text-sm leading-relaxed text-muted-foreground">
              {item.a}
            </p>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}

// ─── Category section (right column) ─────────────────────────────────────────

function CategorySection({
  category,
  registerRef,
}: {
  category: Category;
  registerRef: (id: string, el: HTMLElement | null) => void;
}) {
  const Icon = category.icon;
  const ref = useRef<HTMLElement | null>(null);
  const inView = useInView(ref, { once: true, margin: "-12% 0px" });

  return (
    <section
      ref={(el) => {
        registerRef(category.id, el);
        ref.current = el;
      }}
      id={category.id}
      className="scroll-mt-28"
    >
      <motion.div
        initial="hidden"
        animate={inView ? "visible" : "hidden"}
        variants={stagger}
      >
        {/* Section header */}
        <motion.div variants={fadeUp} className="mb-2 flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-primary/10 text-primary">
            <Icon className="h-[18px] w-[18px]" />
          </div>
          <h2 className="text-xl font-bold tracking-tight text-foreground">
            {category.label}
          </h2>
        </motion.div>
        <motion.p variants={fadeUp} className="mb-4 pl-12 text-sm text-muted-foreground">
          {category.blurb}
        </motion.p>

        {/* Questions */}
        <motion.div
          variants={stagger}
          className="rounded-2xl border border-border bg-card/40 p-2 backdrop-blur-sm shadow-soft"
        >
          {category.items.map((item) => (
            <AccordionItem key={item.q} item={item} />
          ))}
        </motion.div>
      </motion.div>
    </section>
  );
}

// ─── Sticky sidebar (left column) ────────────────────────────────────────────

function CategoryNav({
  active,
  onJump,
}: {
  active: string;
  onJump: (id: string) => void;
}) {
  return (
    <motion.nav
      initial="hidden"
      animate="visible"
      variants={stagger}
      className="flex flex-col gap-1.5"
    >
      <motion.span
        variants={fadeUp}
        className="mb-2 px-3 text-xs font-semibold uppercase tracking-widest text-muted-foreground"
      >
        Categories
      </motion.span>
      {CATEGORIES.map((cat) => {
        const Icon = cat.icon;
        const isActive = active === cat.id;
        return (
          <motion.button
            key={cat.id}
            variants={fadeUp}
            onClick={() => onJump(cat.id)}
            className={cn(
              "group flex items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm font-medium transition-all duration-200",
              isActive
                ? "bg-primary/10 text-primary"
                : "text-muted-foreground hover:bg-[var(--overlay-hover)] hover:text-foreground"
            )}
          >
            <Icon
              className={cn(
                "h-4 w-4 shrink-0 transition-transform duration-200 group-hover:scale-110",
                isActive ? "text-primary" : ""
              )}
            />
            <span className="transition-transform duration-200 group-hover:translate-x-0.5">
              {cat.label}
            </span>
            {isActive && (
              <motion.span
                layoutId="faq-active-dot"
                className="ml-auto h-1.5 w-1.5 rounded-full bg-primary"
                style={{ boxShadow: "0 0 8px var(--primary)" }}
              />
            )}
          </motion.button>
        );
      })}
    </motion.nav>
  );
}

// ─── Still need help CTA ─────────────────────────────────────────────────────

function HelpCTA() {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-10% 0px" });

  return (
    <motion.div
      ref={ref}
      initial={{ opacity: 0, y: 36 }}
      animate={inView ? { opacity: 1, y: 0 } : {}}
      transition={{ duration: 0.7, ease: "easeOut" }}
      className="glass-card relative mx-auto mt-24 max-w-3xl overflow-hidden rounded-3xl p-10 text-center"
    >
      {/* Breathing signature gradient */}
      <div
        className="pointer-events-none absolute -inset-1 opacity-60"
        style={{
          background:
            "radial-gradient(60% 80% at 20% 10%, var(--primary), transparent 60%), radial-gradient(60% 80% at 85% 90%, var(--accent), transparent 60%)",
          filter: "blur(48px)",
          animation: "faq-breathe 7s ease-in-out infinite",
        }}
      />

      <div className="relative z-10 flex flex-col items-center gap-5">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/15 text-primary">
          <HelpCircle className="h-6 w-6" />
        </div>
        <div>
          <h3 className="mb-2 text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
            Still have questions?
          </h3>
          <p className="mx-auto max-w-md text-sm leading-relaxed text-muted-foreground">
            Our team responds in under 2 hours during market days. Reach out and
            we&apos;ll get you trading with confidence.
          </p>
        </div>

        <a href="mailto:support@era-dev.fintervue.com" className="faq-cta-btn">
          <span className="relative z-10 flex items-center justify-center gap-2">
            Contact Support
            <ArrowRight className="faq-cta-arrow h-4 w-4" />
          </span>
        </a>
      </div>
    </motion.div>
  );
}

// ─── Page ────────────────────────────────────────────────────────────────────

export default function FAQPage() {
  const [active, setActive] = useState(CATEGORIES[0].id);
  const sectionRefs = useRef<Record<string, HTMLElement | null>>({});

  const registerRef = (id: string, el: HTMLElement | null) => {
    sectionRefs.current[id] = el;
  };

  // Scroll-spy: highlight the category whose section is currently in view.
  useEffect(() => {
    const onScroll = () => {
      const probe = window.scrollY + 180;
      let current = CATEGORIES[0].id;
      for (const cat of CATEGORIES) {
        const el = sectionRefs.current[cat.id];
        if (!el) continue;
        const top = el.getBoundingClientRect().top + window.scrollY;
        if (top <= probe) current = cat.id;
      }
      setActive(current);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const jumpTo = (id: string) => {
    const el = sectionRefs.current[id];
    if (!el) return;
    const top = el.getBoundingClientRect().top + window.scrollY - 110;
    window.scrollTo({ top, behavior: "smooth" });
  };

  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <style>{`
        @keyframes faq-breathe {
          0%, 100% { opacity: 0.45; transform: scale(1); }
          50% { opacity: 0.8; transform: scale(1.06); }
        }
        @keyframes faq-shimmer {
          from { background-position: -200% 0; }
          to { background-position: 200% 0; }
        }
        .faq-cta-btn {
          position: relative;
          display: inline-flex;
          overflow: hidden;
          border-radius: 0.75rem;
          padding: 0.85rem 2rem;
          font-size: 0.85rem;
          font-weight: 700;
          letter-spacing: 0.04em;
          color: var(--primary-foreground);
          background: linear-gradient(135deg, var(--primary), color-mix(in oklch, var(--primary), white 18%));
          box-shadow: 0 8px 28px -8px var(--primary);
          transition: transform 0.25s ease, box-shadow 0.25s ease;
          cursor: pointer;
        }
        .faq-cta-btn:hover {
          transform: translateY(-2px);
          box-shadow: 0 14px 40px -10px var(--primary);
        }
        .faq-cta-btn::after {
          content: "";
          position: absolute;
          inset: 0;
          background: linear-gradient(90deg, transparent 0%, rgba(255,255,255,0.28) 50%, transparent 100%);
          background-size: 200% 100%;
          opacity: 0;
          transition: opacity 0.3s ease;
        }
        .faq-cta-btn:hover::after {
          opacity: 1;
          animation: faq-shimmer 1.2s linear infinite;
        }
        .faq-cta-arrow { transition: transform 0.25s ease; }
        .faq-cta-btn:hover .faq-cta-arrow { transform: translateX(4px); }
      `}</style>

      <Navigation />

      {/* Ambient top accent */}
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[420px] overflow-hidden" aria-hidden>
        <div className="absolute left-1/2 top-[-180px] h-[420px] w-[680px] -translate-x-1/2 rounded-full bg-[radial-gradient(ellipse_at_center,var(--primary),transparent_70%)] opacity-[0.10] blur-[90px]" />
      </div>

      {/* Header */}
      <section className="relative mx-auto max-w-3xl px-6 pb-12 pt-32 text-center">
        <motion.div initial="hidden" animate="visible" variants={stagger}>
          <motion.div
            variants={fadeUp}
            className="mb-5 inline-flex items-center gap-2 rounded-full border border-border bg-card/50 px-4 py-1.5 text-sm text-muted-foreground backdrop-blur-md"
          >
            <Sparkles className="h-3.5 w-3.5 text-primary" />
            Answers, not run-around
          </motion.div>
          <motion.h1
            variants={fadeUp}
            className="text-4xl font-extrabold tracking-tight text-foreground sm:text-5xl"
          >
            Frequently Asked{" "}
            <span
              className="bg-clip-text text-transparent"
              style={{
                backgroundImage:
                  "linear-gradient(135deg, var(--primary), var(--accent))",
              }}
            >
              Questions
            </span>
          </motion.h1>
          <motion.p
            variants={fadeUp}
            className="mx-auto mt-4 max-w-xl text-lg leading-relaxed text-muted-foreground"
          >
            Everything you need to know about the ERA AI platform — the engine,
            your data, billing, and building on our API.
          </motion.p>
        </motion.div>
      </section>

      {/* Two-column body */}
      <div className="mx-auto max-w-6xl px-6 pb-10">
        <div className="grid gap-12 lg:grid-cols-[240px_1fr]">
          {/* Sticky sidebar */}
          <aside className="lg:sticky lg:top-28 lg:self-start">
            <CategoryNav active={active} onJump={jumpTo} />
          </aside>

          {/* Questions */}
          <div className="flex flex-col gap-16">
            {CATEGORIES.map((cat) => (
              <CategorySection key={cat.id} category={cat} registerRef={registerRef} />
            ))}
          </div>
        </div>

        {/* CTA */}
        <HelpCTA />
      </div>

      <Footer />
    </main>
  );
}
