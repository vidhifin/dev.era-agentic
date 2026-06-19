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
    id: "research-valuation",
    label: "Research & Valuation",
    icon: Brain,
    blurb: "How Intrynsic values companies and reasons about them.",
    items: [
      {
        q: "How does Intrynsic value a stock?",
        a: "Intrynsic uses an agentic, multi-model approach. It first classifies the company (growth, mature, cyclical, financial, and so on), selects the most appropriate valuation models, runs each one step-by-step with a transparent chain of reasoning, then applies a sanity check and a weighted consensus to arrive at a fair-value range. You see every assumption and every model's output — not just a single number.",
      },
      {
        q: "Which valuation models does Intrynsic run?",
        a: "More than ten, chosen per company type: DCF, DDM, P/E, P/B (with excess-return for financials), EV/EBITDA, EV/EBIT, EV/Revenue, NAV, a bank-specific FCFE DCF, the VC method for early-stage names, and SOTP for holding companies — plus a Reverse DCF that shows what growth the current price already implies.",
      },
      {
        q: "How accurate are the intrinsic values?",
        a: "They are model estimates, not predictions or price targets. Each is built from historical financials and explicit assumptions — risk-free rate, equity risk premium, terminal growth — that you can adjust yourself. Treat the fair-value range as a well-reasoned starting point for your own due diligence, not a guarantee.",
      },
      {
        q: "How is an intrinsic value different from a broker's price target?",
        a: "A broker's price target usually predicts where the share price might trade over the next year, and is often shaped by sentiment and momentum. Intrynsic's intrinsic value instead estimates what the business is fundamentally worth today from its own cash flows, earnings, and assets — independent of where the crowd is pushing the price. The difference between the two is exactly what the 'Why the gap?' analysis breaks down.",
      },
      {
        q: "What's the difference between Simple and Pro view?",
        a: "Simple view gives a clean, plain-English verdict — roughly what a stock looks worth, why, and the key risks — for everyday investors. Pro view exposes the full machinery: every model's step-by-step working, assumptions you can change, sensitivity tables, and the underlying financial statements. Switch between them anytime with the toggle in the top bar.",
      },
      {
        q: "What can the AI research agent do?",
        a: "It reads annual reports, earnings-call transcripts, and corporate filings, then answers your questions in plain English with citations back to the source. It also synthesises price trends, EPS trajectory, sector comparison, shareholding changes, and recent news into a structured equity note in seconds.",
      },
      {
        q: "Is Intrynsic investment advice?",
        a: "No. Intrynsic is a research and analysis tool. Its outputs are quantitative models and AI summaries based on historical data and assumptions — starting points for your own research, not financial advice. Always do your own due diligence before investing.",
      },
    ],
  },
  {
    id: "data-privacy",
    label: "Data & Privacy",
    icon: ShieldCheck,
    blurb: "Where the data comes from and how yours is handled.",
    items: [
      {
        q: "Where does Intrynsic's data come from?",
        a: "Price history is sourced from public exchange archives, and fundamentals (revenue, EPS, cash flows, balance sheets) from company filings and public financial data providers. Macro series — Nifty, VIX, Repo Rate, CPI, USD/INR, Brent — round out the picture.",
      },
      {
        q: "How fresh is the data?",
        a: "Prices are updated daily after market close across both NSE and BSE. Fundamentals are refreshed after each quarterly results season. The dashboard shows a banner whenever price data is more than a few days stale.",
      },
      {
        q: "How is my data protected?",
        a: "Intrynsic is privacy-first. Your watchlist, portfolio, and research stay yours, and no personally identifiable information is sold. We use secure AI inference for analysis and keep your personal data out of third-party hands.",
      },
      {
        q: "Does Intrynsic hold or move my money?",
        a: "No. Intrynsic is a research platform — it never custodies funds, places trades, or touches your demat or bank accounts. It helps you decide; you act through your own broker.",
      },
      {
        q: "What happens to my data if I cancel?",
        a: "You can export your data at any time, and your personal and portfolio data is removed from active systems after you cancel.",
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
        q: "Is Intrynsic free right now?",
        a: "Yes. While we're in beta, every feature — including everything in Pro and Max — is free for everyone, with no credit card required. Paid plans will be introduced after the beta; nothing is charged until then, and we'll tell you well before anything changes.",
      },
      {
        q: "What plans does Intrynsic offer?",
        a: "Three tiers: Free to explore the platform, Pro for full valuation, unlimited analyses, the AI chat and natural-language screener, and Max which adds daily briefs, portfolio alerts, earnings-call analysis, news sentiment, and broker integration. During the beta all three are unlocked free, so you can try everything; we'll announce plan pricing before the public launch.",
      },
      {
        q: "Do I need to pay or add a card to start?",
        a: "No. You can sign up and use the full platform free during the beta without entering any payment details. We never auto-charge — paid billing only begins after the beta, and only once you actively choose a plan.",
      },
      {
        q: "Can I change plans at any time?",
        a: "Yes. Upgrade or downgrade whenever you like — if you upgrade mid-cycle you're only charged the prorated difference, and downgrades take effect at your next billing date.",
      },
      {
        q: "What payment methods do you accept?",
        a: "All major UPI apps, Visa and Mastercard credit/debit cards, and net banking.",
      },
      {
        q: "Can I cancel anytime?",
        a: "Absolutely — cancel anytime with no penalty, and you keep access through the end of your billing period.",
      },
    ],
  },
  {
    id: "tools-coverage",
    label: "Tools & Coverage",
    icon: Code2,
    blurb: "What's inside the platform and what it covers.",
    items: [
      {
        q: "Which stocks and exchanges does Intrynsic cover?",
        a: "5,000+ NSE & BSE listed companies, with price history going back decades and roughly ten years of fundamentals. A small number of micro-caps and recently listed names may have limited fundamental data.",
      },
      {
        q: "How does the screener work?",
        a: "Screen the whole NSE & BSE universe by fundamentals and valuation — P/E, ROE, debt, growth, market-cap category and more — in plain English, and export the results to Excel. Market-cap buckets follow AMFI's large/mid/small-cap classification.",
      },
      {
        q: "Can I analyse my portfolio?",
        a: "Yes. See your holdings, returns, sector and market-cap exposure, and concentration in one place, with valuation overlays that flag where your portfolio looks rich or cheap versus fair value.",
      },
      {
        q: "What macro and sector tools are included?",
        a: "A macro dashboard (Nifty, VIX, Repo Rate, CPI, USD/INR, Brent, FII/DII flows) plus a Sector Hub that benchmarks any company against its sector and closest peers on growth, margins, returns, and valuation.",
      },
      {
        q: "Can I export the analysis?",
        a: "Yes — you can export valuation workbooks and screener results to Excel for your own records and models. (This is a Pro/Max feature, and it's unlocked free for everyone during the beta.)",
      },
      {
        q: "Can I use Intrynsic on my phone?",
        a: "Yes — Intrynsic runs in any modern mobile browser, with the dashboard, valuation, screener, and AI research all designed to work on smaller screens. There's nothing to install.",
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
            Reach out and we&apos;ll get you researching with confidence.
          </p>
        </div>

        <a href="mailto:support@intrynsic.ai" className="faq-cta-btn">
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
      {/* FAQ structured data — lets Google/AI answer engines lift Q&As directly
          into AI Overviews and rich results. Built from the same CATEGORIES the
          page renders, so the markup always matches the visible content. */}
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{
          __html: JSON.stringify({
            "@context": "https://schema.org",
            "@type": "FAQPage",
            mainEntity: CATEGORIES.flatMap((c) =>
              c.items.map((qa) => ({
                "@type": "Question",
                name: qa.q,
                acceptedAnswer: { "@type": "Answer", text: qa.a },
              })),
            ),
          }),
        }}
      />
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
            Everything you need to know about Intrynsic — how it values companies,
            where the data comes from, your privacy, and pricing.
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
