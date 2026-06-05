"use client";

import { useRef, useState } from "react";
import { motion, useInView, type Variants } from "framer-motion";
import { Cookie, CheckCircle2, XCircle, Info } from "lucide-react";
import { Navigation, Footer } from "../page";
import { cn } from "@/lib/utils";

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 20 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.55, ease: "easeOut" } },
};
const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.08, delayChildren: 0.05 } },
};

const COOKIE_TYPES = [
  {
    id: "strictly-necessary",
    name: "Strictly Necessary",
    required: true,
    description: "These cookies are essential for the platform to function. They manage your session, authentication state, and security tokens. They cannot be disabled.",
    examples: [
      { name: "era_session", purpose: "Maintains your authenticated session", expiry: "Session" },
      { name: "era_token", purpose: "Stores your JWT authentication token", expiry: "48 hours" },
      { name: "__csrf", purpose: "Protects against cross-site request forgery", expiry: "Session" },
    ],
  },
  {
    id: "analytics",
    name: "Analytics",
    required: false,
    description: "These cookies help us understand how the platform is used so we can improve it. Data is anonymised and aggregated — we never track individuals. You can opt out without affecting platform functionality.",
    examples: [
      { name: "_era_analytics", purpose: "Page view and feature usage tracking (anonymised)", expiry: "90 days" },
      { name: "_era_perf", purpose: "Performance metrics — load times, error rates", expiry: "30 days" },
    ],
  },
  {
    id: "preferences",
    name: "Preferences",
    required: false,
    description: "These cookies remember your settings — theme choice, dashboard layout, and notification preferences — so you don't have to reconfigure them on every visit.",
    examples: [
      { name: "era_theme", purpose: "Stores your light/dark mode preference", expiry: "1 year" },
      { name: "era_layout", purpose: "Remembers your dashboard panel arrangement", expiry: "6 months" },
    ],
  },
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

export default function CookiesPage() {
  const [analytics, setAnalytics] = useState(true);
  const [preferences, setPreferences] = useState(true);
  const [saved, setSaved] = useState(false);

  const save = () => {
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  };

  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <Navigation />

      <section className="mx-auto max-w-3xl px-6 pb-10 pt-32">
        <motion.div initial="hidden" animate="visible" variants={stagger}>
          <motion.div variants={fadeUp} className="mb-6 inline-flex items-center gap-2 rounded-full border border-border bg-card/50 px-4 py-1.5 text-sm text-muted-foreground backdrop-blur-md">
            <Cookie className="h-3.5 w-3.5 text-primary" />
            Last updated 1 June 2025
          </motion.div>
          <motion.h1 variants={fadeUp} className="mb-4 text-4xl font-extrabold tracking-tight sm:text-5xl">Cookie Policy</motion.h1>
          <motion.p variants={fadeUp} className="text-lg text-muted-foreground">
            We use three types of cookies — strictly necessary, analytics, and preference. We don&apos;t use advertising or tracking cookies. Here&apos;s exactly what each does and how to control it.
          </motion.p>
        </motion.div>
      </section>

      {/* Cookie controls */}
      <section className="mx-auto max-w-3xl px-6 pb-28">
        <AnimSection className="flex flex-col gap-6">
          {COOKIE_TYPES.map((ct) => {
            const enabled = ct.required ? true : ct.id === "analytics" ? analytics : preferences;
            const setEnabled = ct.id === "analytics" ? setAnalytics : setPreferences;
            return (
              <motion.div key={ct.id} variants={fadeUp} className="overflow-hidden rounded-2xl border border-border bg-card/40 shadow-soft backdrop-blur-sm">
                <div className="flex items-start justify-between gap-4 p-6">
                  <div className="flex-1">
                    <div className="mb-2 flex items-center gap-2">
                      <h2 className="font-bold">{ct.name}</h2>
                      {ct.required ? (
                        <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[10px] font-semibold text-primary">Always on</span>
                      ) : (
                        <span className={cn("rounded-full px-2 py-0.5 text-[10px] font-semibold", enabled ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" : "bg-border text-muted-foreground")}>
                          {enabled ? "Enabled" : "Disabled"}
                        </span>
                      )}
                    </div>
                    <p className="text-sm leading-relaxed text-muted-foreground">{ct.description}</p>
                  </div>
                  {!ct.required && (
                    <button
                      onClick={() => setEnabled((v) => !v)}
                      className={cn(
                        "relative mt-1 h-6 w-11 shrink-0 rounded-full transition-colors duration-300",
                        enabled ? "bg-primary" : "bg-border"
                      )}
                      aria-label={`Toggle ${ct.name} cookies`}
                    >
                      <motion.span
                        className="absolute left-0.5 top-0.5 h-5 w-5 rounded-full bg-background shadow"
                        animate={{ x: enabled ? 20 : 0 }}
                        transition={{ type: "spring", stiffness: 400, damping: 22 }}
                      />
                    </button>
                  )}
                  {ct.required && <CheckCircle2 className="mt-1 h-5 w-5 shrink-0 text-primary" />}
                </div>

                {/* Cookie table */}
                <div className="border-t border-border">
                  <div className="grid grid-cols-3 bg-foreground/[0.02] px-6 py-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                    <span>Name</span><span>Purpose</span><span>Expiry</span>
                  </div>
                  {ct.examples.map((ex, i) => (
                    <div key={ex.name} className={cn("grid grid-cols-3 items-start gap-4 px-6 py-3 text-xs", i % 2 === 0 ? "bg-transparent" : "bg-foreground/[0.015]")}>
                      <span className="font-mono text-[11px] text-primary">{ex.name}</span>
                      <span className="text-muted-foreground">{ex.purpose}</span>
                      <span className="text-muted-foreground">{ex.expiry}</span>
                    </div>
                  ))}
                </div>
              </motion.div>
            );
          })}

          {/* Info note */}
          <motion.div variants={fadeUp} className="flex items-start gap-3 rounded-xl border border-border bg-card/40 p-4 text-sm text-muted-foreground">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
            <p>We do not use advertising, retargeting, or third-party tracking cookies. ERA AI never shares cookie data with ad networks.</p>
          </motion.div>

          {/* Save button */}
          <motion.div variants={fadeUp} className="flex items-center gap-4">
            <button onClick={save} className="rounded-xl bg-primary px-6 py-3 text-sm font-bold text-primary-foreground transition-all hover:opacity-90">
              {saved ? "Preferences saved ✓" : "Save Preferences"}
            </button>
            <span className="text-xs text-muted-foreground">Changes take effect immediately.</span>
          </motion.div>
        </AnimSection>
      </section>

      <Footer />
    </main>
  );
}
