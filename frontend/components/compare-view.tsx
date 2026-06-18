// Presentational comparison view for /compare/[slug]. Server component (no hooks)
// so the page stays SEO-friendly; Navigation/Footer are client islands.
import Link from "next/link";
import { Check, Minus, X, ArrowRight } from "lucide-react";
import { Navigation, Footer } from "@/app/page";
import type { Competitor, Mark } from "@/lib/comparison-data";

function MarkIcon({ m }: { m: Mark }) {
  if (m === "full") return <Check className="mx-auto h-4 w-4 text-primary" aria-label="Yes" />;
  if (m === "part") return <Minus className="mx-auto h-4 w-4 text-amber-500" aria-label="Partial" />;
  return <X className="mx-auto h-4 w-4 text-muted-foreground/40" aria-label="No" />;
}

export function CompareView({ c }: { c: Competitor }) {
  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <Navigation />

      {/* Hero */}
      <section className="mx-auto max-w-4xl px-6 pb-10 pt-32 text-center">
        <p className="text-xs font-semibold uppercase tracking-widest text-muted-foreground">Compare</p>
        <h1 className="mt-2 text-4xl font-extrabold tracking-tight sm:text-5xl">
          Intrynsic <span className="text-muted-foreground font-light">vs</span> {c.name}
        </h1>
        <p className="mx-auto mt-4 max-w-2xl text-lg leading-relaxed text-muted-foreground">{c.tagline}</p>
        <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
          <Link href="/signup" className="inline-flex items-center gap-2 rounded-xl bg-primary px-6 py-3 text-sm font-semibold text-primary-foreground transition-transform hover:-translate-y-0.5">
            Try Intrynsic free <ArrowRight className="h-4 w-4" />
          </Link>
          <Link href="/features" className="inline-flex items-center gap-2 rounded-xl border border-border/60 px-6 py-3 text-sm font-semibold text-foreground/80 transition-colors hover:bg-foreground/[0.04]">
            See features
          </Link>
        </div>
        <p className="mt-3 text-xs text-muted-foreground">Free during beta — every feature unlocked, no card required.</p>
      </section>

      {/* What they do well / where Intrynsic differs */}
      <section className="mx-auto max-w-4xl px-6 pb-4">
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-2xl border border-border/60 bg-card/40 p-6">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">What {c.name} does well</h2>
            <ul className="mt-3 space-y-2">
              {c.theyDoWell.map((t, i) => (
                <li key={i} className="flex gap-2 text-sm leading-relaxed text-foreground/85"><Check className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />{t}</li>
              ))}
            </ul>
          </div>
          <div className="rounded-2xl border border-primary/25 bg-primary/[0.04] p-6">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-primary">Where Intrynsic differs</h2>
            <ul className="mt-3 space-y-2">
              {c.intrynsicEdge.map((t, i) => (
                <li key={i} className="flex gap-2 text-sm leading-relaxed text-foreground/90"><Check className="mt-0.5 h-4 w-4 shrink-0 text-primary" />{t}</li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      {/* Feature matrix */}
      <section className="mx-auto max-w-4xl px-6 py-10">
        <h2 className="mb-4 text-center text-2xl font-bold tracking-tight">Feature by feature</h2>
        <div className="overflow-hidden rounded-2xl border border-border/60">
          <table className="w-full table-fixed text-sm">
            <thead>
              <tr className="bg-foreground/[0.03] text-xs uppercase tracking-wider text-muted-foreground">
                <th className="w-[46%] px-4 py-3 text-left font-semibold">Capability</th>
                <th className="w-[27%] px-3 py-3 text-center font-semibold text-foreground">Intrynsic</th>
                <th className="w-[27%] px-3 py-3 text-center font-semibold">{c.name}</th>
              </tr>
            </thead>
            <tbody>
              {c.features.map((f, i) => (
                <tr key={i} className="border-t border-border/40">
                  <td className="px-4 py-3 leading-snug">{f.label}</td>
                  <td className="px-3 py-3"><MarkIcon m={f.intrynsic} /></td>
                  <td className="px-3 py-3 text-center">
                    <MarkIcon m={f.them} />
                    {f.note && <div className="mx-auto mt-0.5 max-w-[180px] text-center text-[10px] leading-tight text-muted-foreground/70">{f.note}</div>}
                  </td>
                </tr>
              ))}
              <tr className="border-t border-border/40 bg-foreground/[0.02]">
                <td className="px-4 py-3 font-medium">Price</td>
                <td className="px-3 py-3 text-center text-xs font-semibold text-primary">Free in beta</td>
                <td className="px-3 py-3 text-center text-[11px] text-muted-foreground">{c.pricingThem.split(".")[0]}.</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-center text-[11px] text-muted-foreground/70">
          <Check className="inline h-3 w-3 text-primary" /> full · <Minus className="inline h-3 w-3 text-amber-500" /> partial · <X className="inline h-3 w-3 text-muted-foreground/40" /> not really. Compiled from public sources; pricing as of June 2026.
        </p>
      </section>

      {/* Who it's for */}
      <section className="mx-auto max-w-4xl px-6 pb-4">
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-2xl border border-border/60 bg-card/40 p-6">
            <h3 className="font-semibold">Choose {c.name} if…</h3>
            <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{c.chooseThemIf}</p>
          </div>
          <div className="rounded-2xl border border-primary/25 bg-primary/[0.04] p-6">
            <h3 className="font-semibold text-primary">Choose Intrynsic if…</h3>
            <p className="mt-2 text-sm leading-relaxed text-foreground/90">{c.chooseIntrynsicIf}</p>
          </div>
        </div>
      </section>

      {/* Verdict */}
      <section className="mx-auto max-w-3xl px-6 py-10">
        <h2 className="mb-3 text-xl font-bold tracking-tight">The bottom line</h2>
        <p className="text-base leading-relaxed text-foreground/85">{c.verdict}</p>
        <p className="mt-4 text-xs text-muted-foreground">
          {c.name} — founded {c.founded}, {c.hq}. {c.bestKnownFor}
        </p>
        {c.sources.length > 0 && (
          <p className="mt-3 text-xs text-muted-foreground">
            Sources:{" "}
            {c.sources.map((s, i) => (
              <span key={s.url}>
                {i > 0 && " · "}
                <a href={s.url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2 hover:text-foreground">{s.label}</a>
              </span>
            ))}
          </p>
        )}
      </section>

      {/* CTA */}
      <section className="mx-auto max-w-3xl px-6 pb-24">
        <div className="rounded-3xl border border-primary/20 bg-primary/[0.05] p-10 text-center">
          <h2 className="text-2xl font-bold tracking-tight sm:text-3xl">See your stocks valued and explained</h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">Multi-model intrinsic value, AI research over the filings, plain-English screening — free while we&apos;re in beta.</p>
          <Link href="/signup" className="mt-6 inline-flex items-center gap-2 rounded-xl bg-primary px-7 py-3.5 text-sm font-bold text-primary-foreground transition-transform hover:-translate-y-0.5">
            Get started free <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
      </section>

      <Footer />
    </main>
  );
}
