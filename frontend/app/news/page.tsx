"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { NewsView } from "@/components/news-view";
import { Newspaper } from "lucide-react";

export default function NewsPage() {
  return (
    <DashboardLayout
      pageIcon={<Newspaper className="h-4 w-4" />}
      pageTitle="Live Market News"
      showTicker={false}
    >
      <NewsView />
    </DashboardLayout>
  );
}
