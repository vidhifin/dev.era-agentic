"use client";

import { useRef } from "react";
import { motion, useInView, type Variants } from "framer-motion";
import { TrendingUp, Brain, Shield, Users, Globe, Award, ArrowRight, Linkedin } from "lucide-react";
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
  { year: "The idea", title: "A simple frustration", body: "Institutional-grade equity research sat behind expensive terminals — out of reach for everyday Indian investors. We thought it shouldn't be." },
  { year: "Building Intrynsic", title: "Research, reimagined", body: "We built an AI research engine that values companies across many models, reads annual reports and earnings calls, and — crucially — explains its reasoning." },
  { year: "Private beta", title: "In the hands of investors", body: "Intrynsic opened to early users for deep fundamental research across the NSE & BSE universe, learning from how real investors actually research." },
  { year: "Today", title: "Built for India", body: "5,000+ NSE & BSE companies, 10+ valuation models, and a decade of fundamentals — research depth that used to belong only to the professionals." },
];

const TEAM = [
  { name: "Mukul Pandit", role: "Co-founder", bio: "Building Intrynsic to put rigorous equity research in every Indian investor's hands.", initials: "MP", linkedin: "https://www.linkedin.com/in/mukul-pandit-frm/" },
  { name: "Vipin Gupta", role: "Co-founder", bio: "Building the data and engineering behind Intrynsic's research platform.", initials: "VG", linkedin: "https://www.linkedin.com/in/vipingupta16/" },
];

const VALUES = [
  { icon: Brain, title: "No black boxes", body: "Every fair value is built from real financials and explicit assumptions you can see and adjust. No hand-waving, no mystery numbers." },
  { icon: Shield, title: "Show the reasoning", body: "Intrynsic shows its work — every model, every assumption, and the logic behind the number. An estimate you can't scrutinise isn't worth much." },
  { icon: Users, title: "Democratise research", body: "Institutional-grade research shouldn't require an institutional budget. Intrynsic is priced so any serious investor gets the same depth as a professional desk." },
  { icon: Globe, title: "Built for India", body: "Designed around the Indian market — NSE & BSE coverage, AMFI cap categories, and India macro — not retrofitted from somewhere else." },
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
            Built in India, for India
          </motion.div>
          <motion.h1 variants={fadeUp} className="text-3xl font-extrabold tracking-tight sm:text-6xl">
            We built the platform<br />
            <span className="bg-clip-text text-transparent" style={{ backgroundImage: "linear-gradient(135deg, var(--primary), var(--accent))" }}>
              we wish existed.
            </span>
          </motion.h1>
          <motion.p variants={fadeUp} className="mx-auto mt-6 max-w-2xl text-lg leading-relaxed text-muted-foreground">
            Intrynsic was born from a simple frustration — serious equity research sat behind expensive terminals while everyday investors made do with surface-level numbers. We&apos;re changing that.
          </motion.p>
        </motion.div>

        <AnimSection className="mt-14 grid grid-cols-2 gap-4 rounded-2xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm sm:grid-cols-4">
          {[
            { value: "5,000+", label: "Stocks covered" },
            { value: "NSE & BSE", label: "Exchanges" },
            { value: "10+", label: "Valuation models" },
            { value: "10-Yr", label: "Fundamentals" },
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
          <div className="mx-auto grid max-w-2xl gap-6 sm:grid-cols-2">
            {TEAM.map(({ name, role, bio, initials, linkedin }) => (
              <motion.div key={name} variants={fadeUp} className="flex flex-col rounded-2xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm">
                <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-primary/10 text-lg font-bold text-primary">{initials}</div>
                <h3 className="font-bold">{name}</h3>
                <p className="mb-3 text-xs font-medium text-primary">{role}</p>
                <p className="flex-1 text-xs leading-relaxed text-muted-foreground">{bio}</p>
                <div className="mt-4 flex gap-2">
                  <a href={linkedin} target="_blank" rel="noopener noreferrer" aria-label={`${name} on LinkedIn`} className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-lg border border-border text-muted-foreground transition-colors hover:text-foreground"><Linkedin className="h-3.5 w-3.5" /></a>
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
              <h2 className="mb-3 text-2xl font-bold">Ready to research with conviction?</h2>
              <p className="mb-6 text-sm text-muted-foreground">Join the investors who stopped guessing and started reasoning.</p>
              <Link href="/signup" className="inline-flex items-center gap-2 rounded-xl bg-primary px-7 py-3.5 text-sm font-bold text-primary-foreground transition-all hover:opacity-90">
                Get Started Free <ArrowRight className="h-4 w-4" />
              </Link>
            </div>
          </motion.div>
        </AnimSection>
      </section>

      <Footer />
    </main>
  );
}
