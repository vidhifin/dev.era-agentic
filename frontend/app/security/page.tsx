"use client";

import { useRef } from "react";
import { motion, useInView, type Variants } from "framer-motion";
import { ShieldCheck, Lock, Eye, Server, Key, AlertTriangle, ArrowRight, CheckCircle2, Mail } from "lucide-react";
import { Navigation, Footer } from "../page";

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 24 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.6, ease: "easeOut" } },
};
const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.09, delayChildren: 0.05 } },
};

const PILLARS = [
  {
    icon: Lock,
    title: "Encryption Everywhere",
    body: "All data in transit is encrypted via TLS 1.3. All data at rest uses AES-256. Your broker OAuth tokens, OTP secrets, and payment data are never stored in plain text — ever.",
    checks: ["TLS 1.3 for all HTTP traffic", "AES-256 at rest", "Encrypted database backups", "Secrets stored in hardware-backed vault"],
  },
  {
    icon: Key,
    title: "Authentication & Access Control",
    body: "ERA AI enforces phone or email OTP verification on every new login. Broker connections use scoped OAuth tokens — we request the minimum permissions required and never store credentials.",
    checks: ["OTP on every login", "JWT with 48-hour expiry", "Scoped broker OAuth (no passwords stored)", "Immediate revocation on disconnect"],
  },
  {
    icon: Eye,
    title: "Monitoring & Incident Response",
    body: "Continuous real-time monitoring covers every authentication event, API call, and data access. Anomalous patterns trigger automated alerts and a 4-hour incident response SLA.",
    checks: ["24/7 automated threat detection", "4-hour incident response SLA", "Immutable audit logs", "Automated account lockout on anomaly"],
  },
  {
    icon: Server,
    title: "Infrastructure & Data Residency",
    body: "All production infrastructure runs in India-based data centres compliant with applicable data residency requirements. We use isolated environments per service and regular penetration testing.",
    checks: ["India-based servers", "Service isolation (no shared DB)", "Quarterly penetration testing", "SOC 2 Type II roadmap"],
  },
];

const DISCLOSURES = [
  { date: "Feb 2025", severity: "Low", title: "Unvalidated redirect in OAuth callback", resolution: "Patch deployed within 6 hours of report. No user data accessed. Reporter rewarded under our bug bounty programme." },
  { date: "Nov 2024", severity: "Informational", title: "Verbose error messages in staging endpoint", resolution: "Staging environment hardened. Error messages sanitised. No production impact." },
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

export default function SecurityPage() {
  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <Navigation />

      {/* Hero */}
      <section className="mx-auto max-w-4xl px-6 pb-14 pt-32 text-center">
        <motion.div initial="hidden" animate="visible" variants={stagger}>
          <motion.div variants={fadeUp} className="mb-6 inline-flex items-center gap-2 rounded-full border border-border bg-card/50 px-4 py-1.5 text-sm text-muted-foreground backdrop-blur-md">
            <ShieldCheck className="h-3.5 w-3.5 text-primary" />
            Security & Trust
          </motion.div>
          <motion.h1 variants={fadeUp} className="text-5xl font-extrabold tracking-tight sm:text-6xl">
            Security isn&apos;t a feature.{" "}
            <span className="bg-clip-text text-transparent" style={{ backgroundImage: "linear-gradient(135deg, var(--primary), var(--accent))" }}>
              It&apos;s the foundation.
            </span>
          </motion.h1>
          <motion.p variants={fadeUp} className="mx-auto mt-6 max-w-xl text-lg text-muted-foreground">
            ERA AI routes real money on live markets. We engineer security with the same rigour institutional desks apply to their trading infrastructure.
          </motion.p>
        </motion.div>

        {/* Status badge */}
        <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.5, duration: 0.5 }}
          className="mt-10 inline-flex items-center gap-3 rounded-2xl border border-emerald-500/30 bg-emerald-500/10 px-6 py-3">
          <span className="relative flex h-2.5 w-2.5">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
            <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-emerald-400" />
          </span>
          <span className="text-sm font-semibold text-emerald-600 dark:text-emerald-400">All systems operational · 99.97% uptime (30d)</span>
        </motion.div>
      </section>

      {/* Pillars */}
      <section className="mx-auto max-w-5xl px-6 pb-16">
        <AnimSection className="grid gap-6 sm:grid-cols-2">
          {PILLARS.map(({ icon: Icon, title, body, checks }) => (
            <motion.div key={title} variants={fadeUp} className="rounded-2xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm">
              <div className="mb-4 flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10 text-primary">
                <Icon className="h-5 w-5" />
              </div>
              <h3 className="mb-2 font-bold">{title}</h3>
              <p className="mb-4 text-sm leading-relaxed text-muted-foreground">{body}</p>
              <ul className="flex flex-col gap-2">
                {checks.map((c) => (
                  <li key={c} className="flex items-start gap-2 text-xs text-muted-foreground">
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary" />
                    {c}
                  </li>
                ))}
              </ul>
            </motion.div>
          ))}
        </AnimSection>
      </section>

      {/* Responsible disclosure */}
      <section className="mx-auto max-w-4xl px-6 pb-16">
        <AnimSection>
          <motion.h2 variants={fadeUp} className="mb-2 text-2xl font-bold">Responsible Disclosure</motion.h2>
          <motion.p variants={fadeUp} className="mb-8 text-sm text-muted-foreground">
            We run a coordinated vulnerability disclosure programme. Security researchers who responsibly report valid vulnerabilities are credited and compensated. We commit to a 48-hour initial response and 30-day remediation target for critical issues.
          </motion.p>
          <div className="flex flex-col gap-4">
            {DISCLOSURES.map((d) => (
              <motion.div key={d.title} variants={fadeUp} className="rounded-2xl border border-border bg-card/40 p-5 shadow-soft backdrop-blur-sm">
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${d.severity === "Low" ? "bg-amber-500/10 text-amber-600 dark:text-amber-400" : "bg-primary/10 text-primary"}`}>{d.severity}</span>
                  <span className="text-xs text-muted-foreground">{d.date}</span>
                </div>
                <h3 className="mb-1 font-semibold">{d.title}</h3>
                <p className="text-sm text-muted-foreground">{d.resolution}</p>
              </motion.div>
            ))}
          </div>
        </AnimSection>
      </section>

      {/* CTA */}
      <section className="mx-auto max-w-3xl px-6 pb-28">
        <AnimSection>
          <motion.div variants={fadeUp} className="glass-card relative overflow-hidden rounded-3xl p-10 text-center">
            <div className="pointer-events-none absolute -inset-1 opacity-35" style={{ background: "radial-gradient(60% 80% at 30% 20%, var(--primary), transparent 60%), radial-gradient(50% 70% at 80% 80%, var(--accent), transparent 60%)", filter: "blur(48px)" }} />
            <div className="relative z-10">
              <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/15 text-primary">
                <AlertTriangle className="h-6 w-6" />
              </div>
              <h2 className="mb-2 text-2xl font-bold">Found a vulnerability?</h2>
              <p className="mb-6 text-sm text-muted-foreground">Report it responsibly and we&apos;ll respond within 48 hours. Valid reports are rewarded.</p>
              <a href="mailto:security@erainvest.ai" className="inline-flex items-center gap-2 rounded-xl bg-primary px-7 py-3.5 text-sm font-bold text-primary-foreground transition-all hover:opacity-90">
                <Mail className="h-4 w-4" />
                security@erainvest.ai
              </a>
            </div>
          </motion.div>
        </AnimSection>
      </section>

      <Footer />
    </main>
  );
}
