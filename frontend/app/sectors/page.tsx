"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { SectorHubView } from "@/components/sector-hub-view";
import { Layers } from "lucide-react";

export default function SectorsPage() {
  return (
    <DashboardLayout
      pageIcon={<Layers className="h-4 w-4" />}
      pageTitle="Sector Hub"
    >
      <SectorHubView />
    </DashboardLayout>
  );
}
