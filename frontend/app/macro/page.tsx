"use client";

import { AppSidebar } from "@/components/app-sidebar";
import { MacroTicker } from "@/components/macro-ticker";
import { MacroAnalysisView } from "@/components/macro-analysis-view";

export default function MacroPage() {
  return (
    <div className="min-h-screen bg-background">
      <AppSidebar />
      
      <main className="pl-16 lg:pl-64">
        <MacroTicker />
        
        <div className="p-4 lg:p-6">
          <MacroAnalysisView />
        </div>
      </main>
    </div>
  );
}
