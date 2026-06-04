"use client";

import { Navigation, SolutionSection, Footer } from "../page";

export default function HowItWorksPage() {
  return (
    <main className="min-h-screen bg-background overflow-x-hidden pt-16">
      <Navigation />
      <div className="py-12">
        <SolutionSection />
      </div>
      <Footer />
    </main>
  );
}
