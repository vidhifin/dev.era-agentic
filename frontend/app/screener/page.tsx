"use client";

import { AppSidebar } from "@/components/app-sidebar";
import { MacroTicker } from "@/components/macro-ticker";
import { ScreenerView } from "@/components/screener-view";
import {
  LayoutDashboard, Filter, Bot, User, MoreHorizontal, Menu, TrendingUp, Search,
} from "lucide-react";
import { useState, useEffect, useCallback } from "react";
import { usePathname, useRouter } from "next/navigation";
import Link from "next/link";

// ── Sidebar width hook (mirrors dashboard) ──────────────────────────────────
function useSidebarWidth(): string {
  const [collapsed, setCollapsed] = useState(() => {
    if (typeof window === "undefined") return false;
    return localStorage.getItem("era_sidebar_collapsed") === "true";
  });
  useEffect(() => {
    const handler = (e: StorageEvent) => {
      if (e.key === "era_sidebar_collapsed") setCollapsed(e.newValue === "true");
    };
    window.addEventListener("storage", handler);
    return () => window.removeEventListener("storage", handler);
  }, []);
  return collapsed ? "lg:pl-16" : "lg:pl-64";
}

// ── Mobile bottom nav ────────────────────────────────────────────────────────
const BOTTOM_NAV = [
  { label: "Dashboard", href: "/dashboard",        icon: LayoutDashboard },
  { label: "Screener",  href: "/screener",         icon: Filter          },
  { label: "AI",        href: "/ai-research",      icon: Bot             },
  { label: "Profile",   href: "/dashboard/profile",icon: User            },
  { label: "More",      href: "#more",             icon: MoreHorizontal  },
] as const;

function MobileBottomNav({ onMore }: { onMore: () => void }) {
  const currentPath = usePathname();
  const nav = useRouter();
  return (
    <nav className="fixed bottom-0 left-0 right-0 z-40 flex lg:hidden border-t border-border/50 bg-sidebar/95 backdrop-blur-md">
      {BOTTOM_NAV.map(({ label, href, icon: Icon }) => {
        const isMore = href === "#more";
        const isActive = !isMore && currentPath === href;
        return (
          <button key={label}
            onClick={() => { if (isMore) { onMore(); return; } nav.push(href); }}
            className={`relative flex flex-1 flex-col items-center justify-center gap-0.5 py-3 text-[10px] font-medium transition-colors ${isActive ? "text-primary" : "text-muted-foreground hover:text-foreground"}`}
            aria-current={isActive ? "page" : undefined}
          >
            {isActive && <span className="absolute top-0 left-1/2 -translate-x-1/2 h-0.5 w-8 rounded-b-full bg-primary" />}
            <Icon className={`h-5 w-5 ${isActive ? "text-primary" : ""}`} />
            {label}
          </button>
        );
      })}
    </nav>
  );
}

export default function ScreenerPage() {
  const sidebarPadding = useSidebarWidth();
  const openMobileSidebar = useCallback(() => {
    window.dispatchEvent(new Event("era:toggle-sidebar"));
  }, []);

  return (
    <div className="min-h-screen bg-background">
      <AppSidebar />
      <MobileBottomNav onMore={openMobileSidebar} />

      <main className={`pl-0 ${sidebarPadding} transition-[padding] duration-300`}>
        {/* Desktop macro ticker */}
        <div className="hidden lg:block"><MacroTicker /></div>

        {/* Mobile top bar */}
        <div className="sticky top-0 z-30 lg:hidden flex items-center gap-3 px-4 py-3 border-b border-border/50 bg-background/90 backdrop-blur-md">
          <button onClick={openMobileSidebar} className="rounded-lg p-2 hover:bg-muted/50 transition-colors" aria-label="Open menu">
            <Menu className="h-5 w-5" />
          </button>
          <div className="flex items-center gap-1.5 shrink-0">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-primary/20">
              <TrendingUp className="h-4 w-4 text-primary" />
            </div>
            <span className="text-base font-semibold tracking-tight">Intrynsic<span className="text-primary"> AI</span></span>
          </div>
          <div className="flex-1" />
          <Link href="/screener" className="flex items-center gap-1.5 rounded-lg bg-primary/10 px-3 py-1.5 text-xs font-semibold text-primary">
            <Filter className="h-3.5 w-3.5" /> Screener
          </Link>
        </div>

        {/* Desktop sticky bar */}
        <div className="hidden lg:flex sticky top-0 z-20 items-center justify-between gap-4 px-6 py-3 border-b border-border/30 bg-background/80 backdrop-blur-md">
          <div className="flex items-center gap-2">
            <Filter className="h-4 w-4 text-primary" />
            <span className="text-sm font-semibold">Stock Screener</span>
          </div>
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <Search className="h-3.5 w-3.5" />
            Filter across 5,200+ NSE &amp; BSE instruments
          </div>
        </div>

        <div className="p-4 lg:p-6 pb-20 lg:pb-6">
          <ScreenerView />
        </div>
      </main>
    </div>
  );
}
