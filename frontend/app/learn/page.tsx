"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { LearningView } from "@/components/learning-view";
import { GraduationCap } from "lucide-react";

export default function LearnPage() {
  return (
    <DashboardLayout
      pageIcon={<GraduationCap className="h-4 w-4" />}
      pageTitle="Knowledge Base"
    >
      <LearningView />
    </DashboardLayout>
  );
}
