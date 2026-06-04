"use client";

import { Navigation, FeaturesSection, Footer } from "../page";

export default function FeaturesPage() {
  return (
    <main className="min-h-screen bg-background overflow-x-hidden pt-16">
      <Navigation />
      <div className="py-12">
        <FeaturesSection />
      </div>
      <Footer />
    </main>
  );
}
