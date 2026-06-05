"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { MacroAnalysisView } from "@/components/macro-analysis-view";
import { TrendingUp } from "lucide-react";

export default function MacroPage() {
  return (
    <DashboardLayout
      pageIcon={<TrendingUp className="h-4 w-4" />}
      pageTitle="Macro Analysis"
    >
      <MacroAnalysisView />
    </DashboardLayout>
  );
}
