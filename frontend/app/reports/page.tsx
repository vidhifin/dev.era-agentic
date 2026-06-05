"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { ReportAnalysisView } from "@/components/report-analysis-view";
import { ScrollText } from "lucide-react";

export default function ReportsPage() {
  return (
    <DashboardLayout
      pageIcon={<ScrollText className="h-4 w-4" />}
      pageTitle="Report Analysis"
    >
      <ReportAnalysisView />
    </DashboardLayout>
  );
}
