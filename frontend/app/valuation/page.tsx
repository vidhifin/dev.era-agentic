"use client";

import { AppSidebar } from "@/components/app-sidebar";
import { MacroTicker } from "@/components/macro-ticker";
import { ValuationView } from "@/components/valuation-view";

// Re-exporting default to force IDE language server refresh
export default function ValuationPage() {
  return (
    <div className="min-h-screen bg-background">
      <AppSidebar />
      
      <main className="pl-16 lg:pl-64">
        <MacroTicker />
        
        <div className="p-4 lg:p-6">
          <ValuationView />
        </div>
      </main>
    </div>
  );
}
