"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { ValuationView } from "@/components/valuation-view";
import { Calculator } from "lucide-react";

export default function ValuationPage() {
  return (
    <DashboardLayout
      pageIcon={<Calculator className="h-4 w-4" />}
      pageTitle="Equity Valuation Engine"
    >
      <ValuationView />
    </DashboardLayout>
  );
}
