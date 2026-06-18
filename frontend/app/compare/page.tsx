import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Navigation, Footer } from "@/app/page";
import { COMPETITORS } from "@/lib/comparison-data";

export const metadata: Metadata = {
  title: "Compare Intrynsic — the AI-native alternative to Screener, Tickertape, Trendlyne & more",
  description:
    "See how Intrynsic compares to Screener.in, Tickertape, Trendlyne, Value Research, Finology Ticker, StockInsights and Multibagg — multi-model intrinsic valuation, AI research over filings, and natural-language screening.",
  alternates: { canonical: "/compare" },
};

export default function CompareHub() {
  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <Navigation />

      <section className="mx-auto max-w-4xl px-6 pb-8 pt-32 text-center">
        <p className="text-xs font-semibold uppercase tracking-widest text-muted-foreground">Compare</p>
        <h1 className="mt-2 text-4xl font-extrabold tracking-tight sm:text-5xl">
          How Intrynsic stacks up
        </h1>
        <p className="mx-auto mt-4 max-w-2xl text-lg leading-relaxed text-muted-foreground">
          Honest, side-by-side comparisons with the tools Indian investors use most. We give credit where it&apos;s due — and show where an AI-native platform that values the company for you is different.
        </p>
      </section>

      <section className="mx-auto max-w-4xl px-6 pb-24">
        <div className="grid gap-4 sm:grid-cols-2">
          {COMPETITORS.map((c) => (
            <Link
              key={c.slug}
              href={`/compare/${c.slug}`}
              className="group flex flex-col rounded-2xl border border-border/60 bg-card/40 p-6 transition-all hover:-translate-y-0.5 hover:border-primary/30 hover:bg-card/60"
            >
              <div className="flex items-center justify-between">
                <h2 className="text-lg font-bold tracking-tight">
                  Intrynsic <span className="font-light text-muted-foreground">vs</span> {c.name}
                </h2>
                <ArrowRight className="h-4 w-4 text-muted-foreground transition-transform group-hover:translate-x-1 group-hover:text-primary" />
              </div>
              <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{c.tagline}</p>
            </Link>
          ))}
        </div>
      </section>

      <Footer />
    </main>
  );
}
