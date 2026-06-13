"use client";

/**
 * Shared inner-app layout. Renders the global TopNav, an optional macro ticker,
 * an optional page-title header, the page content, and the floating AI chat.
 *
 * Props are unchanged from the previous sidebar-based version so existing pages
 * keep working — pageIcon/pageTitle/headerRight now render in a slim header row
 * beneath the top nav instead of a sticky sidebar bar.
 */

import { type ReactNode } from "react";
import { TopNav } from "@/components/top-nav";
import { FloatingChat } from "@/components/floating-chat";
import { MacroTicker } from "@/components/macro-ticker";
import { cn } from "@/lib/utils";

interface DashboardLayoutProps {
  pageIcon?: ReactNode;
  pageTitle?: string;
  headerRight?: ReactNode;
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
  return (
    <div className="min-h-screen bg-background">
      <TopNav />

      {showTicker && (
        <div className="hidden lg:block">
          <MacroTicker />
        </div>
      )}

      <main>
        {(pageTitle || headerRight) && (
          <div className="flex items-center justify-between gap-4 px-4 lg:px-6 py-3 border-b border-border/30">
            <div className="flex items-center gap-2 min-w-0">
              {pageIcon && <span className="text-primary shrink-0">{pageIcon}</span>}
              {pageTitle && <span className="text-sm font-semibold truncate">{pageTitle}</span>}
            </div>
            {headerRight && <div className="shrink-0">{headerRight}</div>}
          </div>
        )}

        <div className={cn("p-4 lg:p-6", className)}>
          {children}
        </div>
      </main>

      <FloatingChat />
    </div>
  );
}
