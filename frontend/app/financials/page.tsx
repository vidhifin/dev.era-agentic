"use client";

import { useState } from "react";
import { DashboardLayout } from "@/components/dashboard-layout";
import { FinancialsView } from "@/components/financials-view";
import { Table2 } from "lucide-react";

export default function FinancialsPage() {
  // Deep-link support: /financials?ticker=SYM shows that stock's statements.
  const [ticker] = useState(() => {
    if (typeof window === "undefined") return "";
    return (new URLSearchParams(window.location.search).get("ticker") || "").toUpperCase().trim();
  });

  return (
    <DashboardLayout pageTitle="Financials" pageIcon={<Table2 className="h-4 w-4" />}>
      <FinancialsView ticker={ticker} />
    </DashboardLayout>
  );
}
