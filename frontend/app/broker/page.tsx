"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { BrokerView } from "@/components/broker-view";
import { Briefcase } from "lucide-react";

export default function BrokerPage() {
  return (
    <DashboardLayout
      pageIcon={<Briefcase className="h-4 w-4" />}
      pageTitle="Broker Connect"
    >
      <BrokerView />
    </DashboardLayout>
  );
}
