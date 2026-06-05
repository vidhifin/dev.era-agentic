"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { MarketSignalsView } from "@/components/market-signals-view";
import { Activity } from "lucide-react";

export default function SignalsPage() {
  return (
    <DashboardLayout
      pageIcon={<Activity className="h-4 w-4" />}
      pageTitle="Market Signals"
    >
      <MarketSignalsView />
    </DashboardLayout>
  );
}
