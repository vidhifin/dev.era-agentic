"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { ScreenerView } from "@/components/screener-view";

export default function ScreenerPage() {
  // ScreenerView renders its own page header; the global TopNav (with search +
  // Simple/Pro toggle) and floating chat come from DashboardLayout.
  return (
    <DashboardLayout>
      <ScreenerView />
    </DashboardLayout>
  );
}
