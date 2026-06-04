"use client";

import { Navigation, FAQSection, Footer } from "../page";

export default function FAQPage() {
  return (
    <main className="min-h-screen bg-background overflow-x-hidden pt-16">
      <Navigation />
      <div className="py-12">
        <FAQSection />
      </div>
      <Footer />
    </main>
  );
}
