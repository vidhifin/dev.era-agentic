"use client";

import { AppSidebar } from "@/components/app-sidebar";
import { MacroTicker } from "@/components/macro-ticker";
import { ScreenerView } from "@/components/screener-view";

export default function ScreenerPage() {
  return (
    <div className="min-h-screen bg-background">
      <AppSidebar />
      
      <main className="pl-16 lg:pl-64">
        <MacroTicker />
        
        <div className="p-4 lg:p-6">
          <ScreenerView />
        </div>
      </main>
    </div>
  );
}
