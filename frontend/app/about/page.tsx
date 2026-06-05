"use client";

import { useRef } from "react";
import { motion, useInView, type Variants } from "framer-motion";
import { TrendingUp, Brain, Shield, Users, Globe, Award, ArrowRight, Linkedin, Twitter } from "lucide-react";
import Link from "next/link";
import { Navigation, Footer } from "../page";

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 28 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.65, ease: "easeOut" } },
};
const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.1, delayChildren: 0.05 } },
};

const TIMELINE = [
  { year: "2021", title: "The Problem Identified", body: "Our founders — quant traders at a Tier-1 Indian fund — noticed that institutional-grade intelligence was gatekept behind multi-crore software licenses. Retail traders were flying blind." },
  { year: "2022", title: "First Signal, First Trade", body: "After 14 months of model development, ERA's neural signal engine produced its first live recommendation. It was profitable. More importantly, it was explainable." },
  { year: "2023", title: "Private Beta", body: "500 hand-selected traders put ERA through 10,000+ live sessions. Signal accuracy exceeded 73%. Execution latency dropped to 4.2 ms. The waitlist hit 12,000 in six weeks." },
  { year: "2024", title: "Public Launch", body: "ERA AI opened to the public with NSE, BSE, and MCX coverage, a full backtesting engine, and live broker connectivity. ₹420 Cr+ routed in the first quarter." },
];

const TEAM = [
  { name: "Arjun Mehta", role: "Co-founder & CEO", bio: "Former quant lead at IIFL Securities. IIT Bombay, IIM Ahmedabad. Built HFT infrastructure for 8 years before founding ERA.", initials: "AM" },
  { name: "Priya Ranganathan", role: "Co-founder & CTO", bio: "Ex-Google Brain India. Specialised in transformer architectures for financial time-series. Holds 3 patents in adaptive signal processing.", initials: "PR" },
  { name: "Vikram Sharma", role: "Head of Markets", bio: "20 years on the NSE floor. Managed a ₹1,200 Cr options book. Translates institutional market structure into ERA's execution engine.", initials: "VS" },
  { name: "Anika Desai", role: "Head of Data Science", bio: "PhD in computational finance, IISc. Pioneered ERA's FinBERT pipeline. Previously at Citadel's Singapore desk.", initials: "AD" },
];

const VALUES = [
  { icon: Brain, title: "Intelligence without noise", body: "Every signal is stress-tested against 10 years of data and three major market crashes. If it doesn't survive adversarial testing, it doesn't reach you." },
  { icon: Shield, title: "Radical transparency", body: "We publish monthly performance attribution, confidence intervals, and failure modes. An edge you can't scrutinise is an edge you can't trust." },
  { icon: Users, title: "Democratise the edge", body: "Institutional-grade analytics shouldn't require institutional capital. ERA is priced so a serious individual trader accesses the same intelligence as a prop desk." },
  { icon: Globe, title: "Built for Bharat", body: "Our models are trained on Indian market microstructure — not retrofitted US data. We understand circuit breakers, F&O expiry dynamics, and SGX arbitrage natively." },
];

function AnimSection({ children, className }: { children: React.ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-10% 0px" });
  return (
    <motion.div ref={ref} initial="hidden" animate={inView ? "visible" : "hidden"} variants={stagger} className={className}>
      {children}
    </motion.div>
  );
}

export default function AboutPage() {
  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <Navigation />

      {/* Hero */}
      <section className="mx-auto max-w-5xl px-6 pb-16 pt-32">
        <motion.div initial="hidden" animate="visible" variants={stagger} className="text-center">
          <motion.div variants={fadeUp} className="mb-6 inline-flex items-center gap-2 rounded-full border border-border bg-card/50 px-4 py-1.5 text-sm text-muted-foreground backdrop-blur-md">
            <TrendingUp className="h-3.5 w-3.5 text-primary" />
            Founded in Mumbai, 2021
          </motion.div>
          <motion.h1 variants={fadeUp} className="text-5xl font-extrabold tracking-tight sm:text-6xl">
            We built the platform<br />
            <span className="bg-clip-text text-transparent" style={{ backgroundImage: "linear-gradient(135deg, var(--primary), var(--accent))" }}>
              we wish existed.
            </span>
          </motion.h1>
          <motion.p variants={fadeUp} className="mx-auto mt-6 max-w-2xl text-lg leading-relaxed text-muted-foreground">
            ERA AI was born from frustration — watching institutional intelligence sit behind multi-crore paywalls while retail traders navigated markets with blunt instruments. We fixed that.
          </motion.p>
        </motion.div>

        <AnimSection className="mt-14 grid grid-cols-2 gap-4 rounded-2xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm sm:grid-cols-4">
          {[
            { value: "3,400+", label: "Active traders" },
            { value: "₹420 Cr+", label: "Volume routed" },
            { value: "73.4%", label: "Signal accuracy" },
            { value: "4.2 ms", label: "Avg execution" },
          ].map(({ value, label }) => (
            <motion.div key={label} variants={fadeUp} className="flex flex-col items-center gap-1 text-center">
              <span className="text-3xl font-extrabold">{value}</span>
              <span className="text-xs text-muted-foreground">{label}</span>
            </motion.div>
          ))}
        </AnimSection>
      </section>

      {/* Values */}
      <section className="mx-auto max-w-5xl px-6 py-16">
        <AnimSection>
          <motion.h2 variants={fadeUp} className="mb-10 text-center text-3xl font-bold">What we stand for</motion.h2>
          <div className="grid gap-6 sm:grid-cols-2">
            {VALUES.map(({ icon: Icon, title, body }) => (
              <motion.div key={title} variants={fadeUp} className="rounded-2xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm">
                <div className="mb-4 flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10 text-primary">
                  <Icon className="h-5 w-5" />
                </div>
                <h3 className="mb-2 font-bold">{title}</h3>
                <p className="text-sm leading-relaxed text-muted-foreground">{body}</p>
              </motion.div>
            ))}
          </div>
        </AnimSection>
      </section>

      {/* Timeline */}
      <section className="mx-auto max-w-3xl px-6 py-16">
        <AnimSection>
          <motion.h2 variants={fadeUp} className="mb-12 text-center text-3xl font-bold">Our journey</motion.h2>
          <div className="relative pl-8">
            <div className="absolute bottom-2 left-0 top-2 w-px bg-border" />
            {TIMELINE.map(({ year, title, body }) => (
              <motion.div key={year} variants={fadeUp} className="relative mb-10 last:mb-0">
                <div className="absolute -left-[29px] top-1 h-3.5 w-3.5 rounded-full border-2 border-primary bg-background" />
                <span className="mb-1 block text-xs font-semibold uppercase tracking-widest text-primary">{year}</span>
                <h3 className="mb-2 text-lg font-bold">{title}</h3>
                <p className="text-sm leading-relaxed text-muted-foreground">{body}</p>
              </motion.div>
            ))}
          </div>
        </AnimSection>
      </section>

      {/* Team */}
      <section className="mx-auto max-w-5xl px-6 py-16">
        <AnimSection>
          <motion.h2 variants={fadeUp} className="mb-10 text-center text-3xl font-bold">The team</motion.h2>
          <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {TEAM.map(({ name, role, bio, initials }) => (
              <motion.div key={name} variants={fadeUp} className="flex flex-col rounded-2xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm">
                <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-primary/10 text-lg font-bold text-primary">{initials}</div>
                <h3 className="font-bold">{name}</h3>
                <p className="mb-3 text-xs font-medium text-primary">{role}</p>
                <p className="flex-1 text-xs leading-relaxed text-muted-foreground">{bio}</p>
                <div className="mt-4 flex gap-2">
                  <span className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-lg border border-border text-muted-foreground transition-colors hover:text-foreground"><Linkedin className="h-3.5 w-3.5" /></span>
                  <span className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-lg border border-border text-muted-foreground transition-colors hover:text-foreground"><Twitter className="h-3.5 w-3.5" /></span>
                </div>
              </motion.div>
            ))}
          </div>
        </AnimSection>
      </section>

      {/* CTA */}
      <section className="mx-auto max-w-3xl px-6 pb-28">
        <AnimSection>
          <motion.div variants={fadeUp} className="glass-card relative overflow-hidden rounded-3xl p-10 text-center">
            <div className="pointer-events-none absolute -inset-1 opacity-40" style={{ background: "radial-gradient(60% 80% at 30% 20%, var(--primary), transparent 60%), radial-gradient(50% 70% at 80% 80%, var(--accent), transparent 60%)", filter: "blur(48px)" }} />
            <div className="relative z-10">
              <Award className="mx-auto mb-4 h-10 w-10 text-primary" />
              <h2 className="mb-3 text-2xl font-bold">Ready to trade with an edge?</h2>
              <p className="mb-6 text-sm text-muted-foreground">Join the traders who stopped guessing and started knowing.</p>
              <Link href="/signup" className="inline-flex items-center gap-2 rounded-xl bg-primary px-7 py-3.5 text-sm font-bold text-primary-foreground transition-all hover:opacity-90">
                Start Free Trial <ArrowRight className="h-4 w-4" />
              </Link>
            </div>
          </motion.div>
        </AnimSection>
      </section>

      <Footer />
    </main>
  );
}
