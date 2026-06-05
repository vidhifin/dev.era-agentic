"use client";

import { useRef } from "react";
import { motion, useInView, type Variants } from "framer-motion";
import { Newspaper, Download, ArrowRight, ExternalLink, Mail } from "lucide-react";
import { Navigation, Footer } from "../page";

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 24 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.6, ease: "easeOut" } },
};
const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.09, delayChildren: 0.05 } },
};

const COVERAGE = [
  { outlet: "Economic Times", date: "14 May 2025", title: "ERA AI clocks ₹420 Crore in routed trades in its first quarter", summary: "The Mumbai-based fintech's institutional-grade signal engine is drawing comparisons to tools used by top prop desks, at a fraction of the cost.", url: "#" },
  { outlet: "Mint", date: "2 Apr 2025", title: "How a quant fund dropout built India's most accurate retail trading AI", summary: "Co-founder Arjun Mehta on leaving a ₹50 Cr AUM desk to build technology that levels the playing field for Indian retail investors.", url: "#" },
  { outlet: "YourStory", date: "19 Mar 2025", title: "ERA AI raises seed round to bring institutional market intelligence to Bharat", summary: "The startup has built a four-model AI ensemble trained specifically on NSE and BSE microstructure, achieving 73.4% signal accuracy in live trading.", url: "#" },
  { outlet: "CNBC TV18", date: "6 Mar 2025", title: "The algo-trading democratisation wave: ERA AI's role in retail market access", summary: "A segment examining how platforms like ERA are enabling retail traders to access smart order routing and sentiment analysis previously reserved for institutions.", url: "#" },
  { outlet: "The Hindu BusinessLine", date: "22 Feb 2025", title: "ERA AI's FinBERT integration makes Indian-language financial news machine-readable", summary: "The company's NLP pipeline now processes Hindi and Tamil financial news for sentiment signals, a first for an Indian retail trading platform.", url: "#" },
  { outlet: "VCCircle", date: "5 Feb 2025", title: "Quant startup ERA AI signs on 3,400 traders in private beta", summary: "The fintech's waitlist grew to 12,000 within six weeks of announcement, with institutional interest from AMCs and family offices.", url: "#" },
];

const ASSETS = [
  { name: "ERA AI Logo Pack", description: "SVG, PNG (light & dark), with and without wordmark", size: "2.1 MB" },
  { name: "Product Screenshots", description: "High-resolution dashboard, screener, and signal views", size: "18.4 MB" },
  { name: "Founder Headshots", description: "Professional photography, all team members", size: "12.7 MB" },
  { name: "ERA AI Brand Guide", description: "Colour palette, typography, usage rules", size: "4.8 MB" },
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

export default function PressPage() {
  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <Navigation />

      {/* Header */}
      <section className="mx-auto max-w-4xl px-6 pb-12 pt-32 text-center">
        <motion.div initial="hidden" animate="visible" variants={stagger}>
          <motion.div variants={fadeUp} className="mb-6 inline-flex items-center gap-2 rounded-full border border-border bg-card/50 px-4 py-1.5 text-sm text-muted-foreground backdrop-blur-md">
            <Newspaper className="h-3.5 w-3.5 text-primary" />
            Press & Media
          </motion.div>
          <motion.h1 variants={fadeUp} className="text-5xl font-extrabold tracking-tight sm:text-6xl">
            ERA AI in the{" "}
            <span className="bg-clip-text text-transparent" style={{ backgroundImage: "linear-gradient(135deg, var(--primary), var(--accent))" }}>
              news.
            </span>
          </motion.h1>
          <motion.p variants={fadeUp} className="mx-auto mt-5 max-w-xl text-lg text-muted-foreground">
            Media coverage, press releases, and brand assets for journalists and partners.
          </motion.p>
        </motion.div>
      </section>

      {/* Stats */}
      <section className="mx-auto max-w-4xl px-6 pb-14">
        <AnimSection className="grid grid-cols-2 gap-4 rounded-2xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm sm:grid-cols-4">
          {[
            { value: "24+", label: "Media mentions" },
            { value: "6", label: "Major outlets" },
            { value: "₹420 Cr+", label: "Routed volume" },
            { value: "12,000+", label: "Waitlist peak" },
          ].map(({ value, label }) => (
            <motion.div key={label} variants={fadeUp} className="flex flex-col items-center gap-1 text-center">
              <span className="text-3xl font-extrabold">{value}</span>
              <span className="text-xs text-muted-foreground">{label}</span>
            </motion.div>
          ))}
        </AnimSection>
      </section>

      {/* Coverage */}
      <section className="mx-auto max-w-4xl px-6 pb-16">
        <AnimSection>
          <motion.h2 variants={fadeUp} className="mb-8 text-2xl font-bold">Recent Coverage</motion.h2>
          <div className="flex flex-col gap-5">
            {COVERAGE.map((item) => (
              <motion.a key={item.title} href={item.url} variants={fadeUp}
                className="group flex items-start gap-5 rounded-2xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm transition-all hover:shadow-float hover:border-primary/30">
                <div className="flex-1">
                  <div className="mb-2 flex flex-wrap items-center gap-2">
                    <span className="rounded-full bg-primary/10 px-2.5 py-0.5 text-[11px] font-bold text-primary">{item.outlet}</span>
                    <span className="text-xs text-muted-foreground">{item.date}</span>
                  </div>
                  <h3 className="mb-1.5 font-bold leading-snug group-hover:text-primary transition-colors">{item.title}</h3>
                  <p className="text-sm text-muted-foreground">{item.summary}</p>
                </div>
                <ExternalLink className="mt-1 h-4 w-4 shrink-0 text-muted-foreground group-hover:text-primary transition-colors" />
              </motion.a>
            ))}
          </div>
        </AnimSection>
      </section>

      {/* Brand assets */}
      <section className="mx-auto max-w-4xl px-6 pb-16">
        <AnimSection>
          <motion.h2 variants={fadeUp} className="mb-8 text-2xl font-bold">Brand Assets</motion.h2>
          <div className="grid gap-4 sm:grid-cols-2">
            {ASSETS.map((asset) => (
              <motion.div key={asset.name} variants={fadeUp} className="group flex items-center gap-4 rounded-2xl border border-border bg-card/40 p-5 shadow-soft backdrop-blur-sm transition-all hover:shadow-float cursor-pointer">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                  <Download className="h-5 w-5" />
                </div>
                <div className="flex-1">
                  <p className="font-semibold">{asset.name}</p>
                  <p className="text-xs text-muted-foreground">{asset.description}</p>
                  <p className="mt-0.5 text-[11px] text-muted-foreground">{asset.size}</p>
                </div>
                <ArrowRight className="h-4 w-4 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-1 group-hover:text-primary" />
              </motion.div>
            ))}
          </div>
        </AnimSection>
      </section>

      {/* Media contact */}
      <section className="mx-auto max-w-3xl px-6 pb-28">
        <AnimSection>
          <motion.div variants={fadeUp} className="glass-card relative overflow-hidden rounded-3xl p-10 text-center">
            <div className="pointer-events-none absolute -inset-1 opacity-35" style={{ background: "radial-gradient(60% 80% at 30% 20%, var(--primary), transparent 60%), radial-gradient(50% 70% at 80% 80%, var(--accent), transparent 60%)", filter: "blur(48px)" }} />
            <div className="relative z-10">
              <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/15 text-primary">
                <Mail className="h-6 w-6" />
              </div>
              <h2 className="mb-2 text-2xl font-bold">Media enquiries</h2>
              <p className="mb-6 text-sm text-muted-foreground">For interviews, data requests, or embargoed briefings, our communications team responds within one business day.</p>
              <a href="mailto:press@erainvest.ai" className="inline-flex items-center gap-2 rounded-xl bg-primary px-7 py-3.5 text-sm font-bold text-primary-foreground transition-all hover:opacity-90">
                press@erainvest.ai <ArrowRight className="h-4 w-4" />
              </a>
            </div>
          </motion.div>
        </AnimSection>
      </section>

      <Footer />
    </main>
  );
}
