"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { AppSidebar } from "@/components/app-sidebar";
import { MacroTicker } from "@/components/macro-ticker";
import { DataOpsView } from "@/components/data-ops-view";
import { DataCorrectionView } from "@/components/data-correction-view";

export default function DataOpsPage() {
  const router = useRouter();
  // "checking" until /me resolves; "ok" only for admin/data_admin; others bounced.
  const [state, setState] = useState<"checking" | "ok">("checking");

  useEffect(() => {
    let alive = true;
    api.get<{ is_data_admin?: boolean }>("/api/auth/me")
      .then((u) => {
        if (!alive) return;
        if (u?.is_data_admin) setState("ok");
        else router.replace("/dashboard");   // logged-in non-(data)admin → bounce
      })
      .catch(() => router.replace("/login")); // unauth (belt-and-suspenders w/ middleware)
    return () => { alive = false; };
  }, [router]);

  if (state !== "ok") {
    return <div className="min-h-screen bg-background" />;
  }

  return (
    <div className="min-h-screen bg-background">
      <AppSidebar />
      <main className="pl-16 lg:pl-64">
        <MacroTicker />
        <div className="p-4 lg:p-6">
          <DataOpsView />
          <DataCorrectionView />
        </div>
      </main>
    </div>
  );
}
