"use client";

import { Navigation, Footer } from "../page";
import { CheckCircle2, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import Link from "next/link";

export default function PricingPage() {
  return (
    <main className="min-h-screen bg-background overflow-x-hidden pt-16">
      <Navigation />
      
      <section className="relative overflow-hidden py-24 lg:py-32">
        <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_top,rgba(var(--primary-rgb),0.15),transparent_50%)]" />
        
        <div className="relative mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-16">
            <h1 className="text-4xl md:text-5xl font-bold tracking-tight text-foreground mb-4">
              Simple, transparent pricing
            </h1>
            <p className="text-lg text-muted-foreground max-w-2xl mx-auto">
              Choose the perfect plan for your trading style. Unlock institutional-grade analytics and AI-powered insights today.
            </p>
          </div>

          <div className="grid gap-8 md:grid-cols-3 max-w-5xl mx-auto">
            {/* Basic Plan */}
            <div className="rounded-2xl border border-border bg-card p-8 shadow-sm flex flex-col">
              <h3 className="text-xl font-semibold text-foreground mb-2">Basic</h3>
              <div className="mb-4">
                <span className="text-4xl font-bold text-foreground">Free</span>
              </div>
              <p className="text-sm text-muted-foreground mb-6">Perfect for getting started and exploring the platform.</p>
              
              <div className="flex-1 space-y-4 mb-8">
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">Delayed Market Data</span>
                </div>
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">Basic AI Chat (10/day)</span>
                </div>
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">Standard Screening</span>
                </div>
                <div className="flex items-center gap-3">
                  <XCircle className="h-5 w-5 text-muted-foreground/50" />
                  <span className="text-sm text-muted-foreground">Real-time Signals</span>
                </div>
                <div className="flex items-center gap-3">
                  <XCircle className="h-5 w-5 text-muted-foreground/50" />
                  <span className="text-sm text-muted-foreground">Custom Algorithms</span>
                </div>
              </div>
              
              <Link href="/signup" className="w-full">
                <Button variant="outline" className="w-full">Get Started</Button>
              </Link>
            </div>

            {/* Pro Plan */}
            <div className="rounded-2xl border-2 border-primary bg-card p-8 shadow-md flex flex-col relative scale-105 z-10">
              <div className="absolute top-0 left-1/2 -translate-x-1/2 -translate-y-1/2 bg-primary text-primary-foreground text-xs font-bold uppercase tracking-wider py-1 px-3 rounded-full">
                Most Popular
              </div>
              <h3 className="text-xl font-semibold text-foreground mb-2">Pro</h3>
              <div className="mb-4">
                <span className="text-4xl font-bold text-foreground">₹999</span>
                <span className="text-muted-foreground">/mo</span>
              </div>
              <p className="text-sm text-muted-foreground mb-6">For active traders who need real-time edge.</p>
              
              <div className="flex-1 space-y-4 mb-8">
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">Real-time Market Data</span>
                </div>
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">Unlimited AI Chat</span>
                </div>
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">Advanced Screener</span>
                </div>
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">Live AI Signals</span>
                </div>
                <div className="flex items-center gap-3">
                  <XCircle className="h-5 w-5 text-muted-foreground/50" />
                  <span className="text-sm text-muted-foreground">Dedicated Account Manager</span>
                </div>
              </div>
              
              <Link href="/signup" className="w-full">
                <Button className="w-full bg-primary text-primary-foreground hover:bg-primary/90">Upgrade to Pro</Button>
              </Link>
            </div>

            {/* Institutional Plan */}
            <div className="rounded-2xl border border-border bg-card p-8 shadow-sm flex flex-col">
              <h3 className="text-xl font-semibold text-foreground mb-2">Institutional</h3>
              <div className="mb-4">
                <span className="text-4xl font-bold text-foreground">Custom</span>
              </div>
              <p className="text-sm text-muted-foreground mb-6">For funds and enterprise teams requiring scale.</p>
              
              <div className="flex-1 space-y-4 mb-8">
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">API Access</span>
                </div>
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">Custom Algorithms</span>
                </div>
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">White-label Reports</span>
                </div>
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">Dedicated Account Manager</span>
                </div>
                <div className="flex items-center gap-3">
                  <CheckCircle2 className="h-5 w-5 text-primary" />
                  <span className="text-sm text-foreground">24/7 Priority Support</span>
                </div>
              </div>
              
              <Button variant="outline" className="w-full">Contact Sales</Button>
            </div>
          </div>
        </div>
      </section>

      <Footer />
    </main>
  );
}
