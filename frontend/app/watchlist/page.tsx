"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { WatchlistView } from "@/components/watchlist-view";
import { Star } from "lucide-react";

export default function WatchlistPage() {
  return (
    <DashboardLayout
      pageIcon={<Star className="h-4 w-4" />}
      pageTitle="Watchlists"
    >
      <WatchlistView />
    </DashboardLayout>
  );
}
