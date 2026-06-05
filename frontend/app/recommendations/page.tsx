"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { RecommendationsView } from "@/components/recommendations-view";
import { Lightbulb } from "lucide-react";

export default function RecommendationsPage() {
  return (
    <DashboardLayout
      pageIcon={<Lightbulb className="h-4 w-4" />}
      pageTitle="Recommendations"
    >
      <RecommendationsView />
    </DashboardLayout>
  );
}
