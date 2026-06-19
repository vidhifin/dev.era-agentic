"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { AppSidebar } from "@/components/app-sidebar";
import { MacroTicker } from "@/components/macro-ticker";
import { DatabaseView } from "@/components/database-view";

export default function DatabasePage() {
  const router = useRouter();
  // "checking" until /me resolves; "ok" only for admin/data_admin; others bounced.
  const [state, setState] = useState<"checking" | "ok">("checking");

  useEffect(() => {
    let alive = true;
    api.get<{ is_data_admin?: boolean }>("/api/auth/me")
      .then((u) => {
        if (!alive) return;
        if (u?.is_data_admin) setState("ok");
        else router.replace("/dashboard");
      })
      .catch(() => router.replace("/login"));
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
          <DatabaseView />
        </div>
      </main>
    </div>
  );
}
