"use client";

/**
 * Shared inner-app layout used by all dashboard sub-pages
 * (News, Sectors, AI Research, Macro, Valuation, Broker Connect).
 *
 * Handles:
 *  - Sidebar width sync via localStorage
 *  - Mobile top bar (hamburger + logo + optional right slot)
 *  - Desktop sticky top bar (icon + title + optional right slot)
 *  - MacroTicker on desktop only
 *  - Mobile bottom navigation bar
 *  - Content clearance for bottom nav (pb-20 lg:pb-0)
 */

import { useState, useEffect, useCallback, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { AppSidebar } from "@/components/app-sidebar";
import { MacroTicker } from "@/components/macro-ticker";
import {
  Menu,
  LayoutDashboard, Filter, Bot, User, MoreHorizontal,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { IntrynsicMark } from "@/components/brand-logo";
import { ViewModeToggle } from "@/components/view-mode-toggle";

// ── Sidebar width ──────────────────────────────────────────────────────────
function useSidebarWidth(): string {
  const [collapsed, setCollapsed] = useState(() => {
    if (typeof window === "undefined") return false;
    return localStorage.getItem("era_sidebar_collapsed") === "true";
  });
  useEffect(() => {
    const h = (e: StorageEvent) => {
      if (e.key === "era_sidebar_collapsed") setCollapsed(e.newValue === "true");
    };
    window.addEventListener("storage", h);
    return () => window.removeEventListener("storage", h);
  }, []);
  return collapsed ? "lg:pl-16" : "lg:pl-64";
}

// ── Mobile bottom nav ──────────────────────────────────────────────────────
const BOTTOM_NAV = [
  { label: "Dashboard", href: "/dashboard",         icon: LayoutDashboard },
  { label: "Screener",  href: "/screener",          icon: Filter          },
  { label: "AI",        href: "/ai-research",       icon: Bot             },
  { label: "Profile",   href: "/dashboard/profile", icon: User            },
  { label: "More",      href: "#more",              icon: MoreHorizontal  },
] as const;

function MobileBottomNav({ onMore }: { onMore: () => void }) {
  const pathname = usePathname();
  const nav = useRouter();
  return (
    <nav className="fixed bottom-0 left-0 right-0 z-40 flex lg:hidden border-t border-border/50 bg-sidebar/95 backdrop-blur-md">
      {BOTTOM_NAV.map(({ label, href, icon: Icon }) => {
        const isMore = href === "#more";
        const isActive = !isMore && pathname === href;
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

// ── Layout component ───────────────────────────────────────────────────────

interface DashboardLayoutProps {
  /** Icon shown in the desktop sticky bar and mobile top bar */
  pageIcon?: ReactNode;
  /** Page title in the desktop sticky bar */
  pageTitle?: string;
  /** Optional slot rendered to the right of the title in the sticky bar */
  headerRight?: ReactNode;
  /** Whether to show the MacroTicker (desktop only) */
  showTicker?: boolean;
  children: ReactNode;
  className?: string;
}

export function DashboardLayout({
  pageIcon,
  pageTitle,
  headerRight,
  showTicker = true,
  children,
  className,
}: DashboardLayoutProps) {
  const sidebarPadding = useSidebarWidth();
  const openMobileSidebar = useCallback(() => {
    window.dispatchEvent(new Event("era:toggle-sidebar"));
  }, []);

  return (
    <div className="min-h-screen bg-background">
      <AppSidebar />
      <MobileBottomNav onMore={openMobileSidebar} />

      <main className={`pl-0 ${sidebarPadding} transition-[padding] duration-300`}>
        {/* MacroTicker – desktop only */}
        {showTicker && (
          <div className="hidden lg:block">
            <MacroTicker />
          </div>
        )}

        {/* Mobile top bar */}
        <div className="sticky top-0 z-30 lg:hidden flex items-center gap-3 px-4 py-3 border-b border-border/50 bg-background/90 backdrop-blur-md">
          <button
            onClick={openMobileSidebar}
            className="rounded-lg p-2 hover:bg-muted/50 transition-colors"
            aria-label="Open menu"
          >
            <Menu className="h-5 w-5" />
          </button>
          <div className="flex items-center gap-1.5 shrink-0">
            <IntrynsicMark className="h-7 w-7" />
            <span className="text-base font-semibold tracking-tight">
              Intryns<span className="text-primary">ic</span>
            </span>
          </div>
          {pageTitle && (
            <span className="text-sm font-medium text-muted-foreground truncate">
              — {pageTitle}
            </span>
          )}
          <div className="ml-auto flex items-center gap-2">
            {headerRight}
            <ViewModeToggle />
          </div>
        </div>

        {/* Desktop sticky bar */}
        <div className="hidden lg:flex sticky top-0 z-20 items-center justify-between gap-4 px-6 py-3 border-b border-border/30 bg-background/80 backdrop-blur-md">
          <div className="flex items-center gap-2">
            {pageIcon && <span className="text-primary">{pageIcon}</span>}
            {pageTitle && <span className="text-sm font-semibold">{pageTitle}</span>}
          </div>
          <div className="flex items-center gap-4">
            {headerRight && <div>{headerRight}</div>}
            <ViewModeToggle />
          </div>
        </div>

        {/* Page content */}
        <div className={cn("p-4 lg:p-6 pb-20 lg:pb-6", className)}>
          {children}
        </div>
      </main>
    </div>
  );
}
