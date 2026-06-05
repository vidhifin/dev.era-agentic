"use client";

import { useRef, useState } from "react";
import { motion, useInView, type Variants } from "framer-motion";
import { Briefcase, MapPin, Clock, ArrowRight, Zap, Heart, Coffee, Globe, ChevronDown } from "lucide-react";
import { Navigation, Footer } from "../page";

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 24 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.6, ease: "easeOut" } },
};
const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.09, delayChildren: 0.05 } },
};

const PERKS = [
  { icon: Zap, title: "Real edge, real stakes", body: "You'll ship code or models that move real money on live Indian markets — not an internal tool nobody sees." },
  { icon: Globe, title: "Remote-first", body: "Work from anywhere in India. We have a Mumbai hub for those who prefer it, but presence is never mandatory." },
  { icon: Heart, title: "Top-tier comp", body: "Competitive salary, ESOP aligned with long-term success, and no-cap learning budget." },
  { icon: Coffee, title: "Deep-work culture", body: "No Jira ceremonies, no standup theatre. Async-first, output-driven, and ruthlessly focused on what matters." },
];

const JOBS = [
  { id: "sr-quant", dept: "Research", title: "Senior Quantitative Researcher", location: "Remote / Mumbai", type: "Full-time", body: "Design and validate alpha-generating factors for Indian equities and derivatives. You'll own the research pipeline from hypothesis to live deployment." },
  { id: "ml-infra", dept: "Engineering", title: "ML Infrastructure Engineer", location: "Remote", type: "Full-time", body: "Build and operate the distributed inference layer that runs our four-model ensemble at <5ms latency. GPU cluster management, model serving, and latency optimisation." },
  { id: "fullstack", dept: "Engineering", title: "Full-Stack Engineer (Trading UI)", location: "Remote / Mumbai", type: "Full-time", body: "Own the real-time trading dashboard — WebSocket data feeds, charting, execution UX, and the mobile experience. Next.js, React, TypeScript." },
  { id: "data-eng", dept: "Data", title: "Data Engineer (Market Data Pipeline)", location: "Remote", type: "Full-time", body: "Design and maintain the high-throughput ingestion pipeline processing 10TB of market and alternative data daily. Experience with streaming architectures essential." },
  { id: "risk", dept: "Research", title: "Risk & Portfolio Analyst", location: "Mumbai", type: "Full-time", body: "Build the real-time portfolio risk engine — Greeks, VaR, tail risk, and cross-asset correlation. You'll work directly with institutional clients on risk frameworks." },
];

const DEPTS = ["All", "Engineering", "Research", "Data"];

function AnimSection({ children, className }: { children: React.ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-8% 0px" });
  return (
    <motion.div ref={ref} initial="hidden" animate={inView ? "visible" : "hidden"} variants={stagger} className={className}>
      {children}
    </motion.div>
  );
}

function JobCard({ job }: { job: typeof JOBS[0] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="overflow-hidden rounded-2xl border border-border bg-card/40 shadow-soft backdrop-blur-sm transition-all hover:shadow-float">
      <button onClick={() => setOpen((o) => !o)} className="flex w-full items-start gap-4 p-6 text-left">
        <div className="flex-1">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <span className="rounded-full bg-primary/10 px-2.5 py-0.5 text-[11px] font-semibold text-primary">{job.dept}</span>
            <span className="flex items-center gap-1 text-xs text-muted-foreground"><MapPin className="h-3 w-3" />{job.location}</span>
            <span className="flex items-center gap-1 text-xs text-muted-foreground"><Clock className="h-3 w-3" />{job.type}</span>
          </div>
          <h3 className="text-base font-bold">{job.title}</h3>
        </div>
        <motion.div animate={{ rotate: open ? 180 : 0 }} transition={{ type: "spring", stiffness: 300, damping: 20 }}>
          <ChevronDown className="mt-1 h-5 w-5 shrink-0 text-muted-foreground" />
        </motion.div>
      </button>
      <motion.div
        initial={false}
        animate={{ height: open ? "auto" : 0, opacity: open ? 1 : 0 }}
        transition={{ duration: 0.35, ease: "easeInOut" }}
        className="overflow-hidden"
      >
        <div className="border-t border-border px-6 pb-6 pt-4">
          <p className="mb-5 text-sm leading-relaxed text-muted-foreground">{job.body}</p>
          <a href={`mailto:careers@erainvest.ai?subject=Application: ${job.title}`} className="inline-flex items-center gap-2 rounded-xl bg-primary px-5 py-2.5 text-sm font-bold text-primary-foreground transition-all hover:opacity-90">
            Apply Now <ArrowRight className="h-4 w-4" />
          </a>
        </div>
      </motion.div>
    </div>
  );
}

export default function CareersPage() {
  const [dept, setDept] = useState("All");
  const filtered = JOBS.filter((j) => dept === "All" || j.dept === dept);

  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <Navigation />

      {/* Hero */}
      <section className="mx-auto max-w-4xl px-6 pb-16 pt-32 text-center">
        <motion.div initial="hidden" animate="visible" variants={stagger}>
          <motion.div variants={fadeUp} className="mb-6 inline-flex items-center gap-2 rounded-full border border-border bg-card/50 px-4 py-1.5 text-sm text-muted-foreground backdrop-blur-md">
            <Briefcase className="h-3.5 w-3.5 text-primary" />
            {JOBS.length} open roles
          </motion.div>
          <motion.h1 variants={fadeUp} className="text-5xl font-extrabold tracking-tight sm:text-6xl">
            Build the future of<br />
            <span className="bg-clip-text text-transparent" style={{ backgroundImage: "linear-gradient(135deg, var(--primary), var(--accent))" }}>
              Indian markets.
            </span>
          </motion.h1>
          <motion.p variants={fadeUp} className="mx-auto mt-6 max-w-xl text-lg leading-relaxed text-muted-foreground">
            Small team, outsized impact. We're looking for people who obsess over market microstructure, love clean systems, and want their work to matter on Day One.
          </motion.p>
        </motion.div>
      </section>

      {/* Perks */}
      <section className="mx-auto max-w-5xl px-6 pb-16">
        <AnimSection className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {PERKS.map(({ icon: Icon, title, body }) => (
            <motion.div key={title} variants={fadeUp} className="rounded-2xl border border-border bg-card/40 p-5 shadow-soft backdrop-blur-sm">
              <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10 text-primary">
                <Icon className="h-5 w-5" />
              </div>
              <h3 className="mb-1.5 font-bold">{title}</h3>
              <p className="text-sm leading-relaxed text-muted-foreground">{body}</p>
            </motion.div>
          ))}
        </AnimSection>
      </section>

      {/* Jobs */}
      <section className="mx-auto max-w-3xl px-6 pb-28">
        <AnimSection>
          <motion.h2 variants={fadeUp} className="mb-6 text-2xl font-bold">Open Roles</motion.h2>
          <motion.div variants={fadeUp} className="mb-6 flex flex-wrap gap-2">
            {DEPTS.map((d) => (
              <button key={d} onClick={() => setDept(d)}
                className={`rounded-full border px-4 py-1.5 text-sm font-medium transition-all ${dept === d ? "border-primary/40 bg-primary/10 text-primary" : "border-border bg-card/40 text-muted-foreground hover:text-foreground"}`}>
                {d}
              </button>
            ))}
          </motion.div>
          <div className="flex flex-col gap-4">
            {filtered.map((job) => <JobCard key={job.id} job={job} />)}
            {filtered.length === 0 && <p className="py-12 text-center text-muted-foreground">No open roles in this department right now.</p>}
          </div>

          <motion.div variants={fadeUp} className="glass-card mt-12 overflow-hidden rounded-3xl p-8 text-center">
            <div className="pointer-events-none absolute -inset-1 opacity-30" style={{ background: "radial-gradient(60% 80% at 50% 0%, var(--primary), transparent 70%)", filter: "blur(40px)" }} />
            <h3 className="mb-2 text-xl font-bold">Don't see your role?</h3>
            <p className="mb-5 text-sm text-muted-foreground">We hire exceptional people regardless of the current opening. Send us your story.</p>
            <a href="mailto:careers@erainvest.ai" className="inline-flex items-center gap-2 rounded-xl bg-primary px-6 py-3 text-sm font-bold text-primary-foreground transition-all hover:opacity-90">
              Get in Touch <ArrowRight className="h-4 w-4" />
            </a>
          </motion.div>
        </AnimSection>
      </section>

      <Footer />
    </main>
  );
}
