"use client";

import { Navigation, Footer } from "../page";
import { ArrowRight } from "lucide-react";
import Link from "next/link";

export default function IntegrationsPage() {
  return (
    <main className="min-h-screen bg-background overflow-x-hidden pt-16">
      <Navigation />
      
      <section className="relative py-24 lg:py-32">
        <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_top,rgba(var(--primary-rgb),0.15),transparent_50%)] pointer-events-none" />
        
        <div className="relative mx-auto max-w-4xl px-4 sm:px-6 lg:px-8 text-center">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-primary/10 text-primary text-sm font-medium mb-6">
            <span className="relative flex h-2 w-2">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-primary opacity-75"></span>
              <span className="relative inline-flex rounded-full h-2 w-2 bg-primary"></span>
            </span>
            Coming Soon
          </div>
          <h1 className="text-4xl md:text-5xl font-bold tracking-tight text-foreground mb-6">
            Integrations
          </h1>
          <p className="text-lg text-muted-foreground mb-10 max-w-2xl mx-auto">
            We're currently building out our Integrations page to provide you with the best possible experience. Check back soon for updates.
          </p>
          <Link href="/">
            <button className="bg-primary text-primary-foreground hover:bg-primary/90 px-6 py-3 rounded-md font-medium inline-flex items-center gap-2 transition-all">
              Return Home <ArrowRight className="h-4 w-4" />
            </button>
          </Link>
        </div>
      </section>

      <Footer />
    </main>
  );
}
