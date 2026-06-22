"use client";

/**
 * Global top navigation bar — replaces the old left AppSidebar.
 *
 * Six primary destinations (Dashboard, Valuation, Screener, Report Analysis,
 * Broker Connect [disabled], More ▾) plus a stock search box, the Simple/Pro
 * view toggle, and a profile menu (theme, admin, logout). Mobile collapses the
 * primary items into a slide-down menu.
 */

import { useState, useEffect, useRef, useCallback } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { cn } from "@/lib/utils";
import {
  LayoutDashboard, Filter, FileText, Briefcase, Calculator,
  ChevronDown, Star, Lightbulb, Activity, TrendingUp, Layers, BookOpen,
  User, LogOut, ShieldAlert, ClipboardCheck, Menu, X,
} from "lucide-react";
import { BrandLogo } from "@/components/brand-logo";
import { Badge } from "@/components/ui/badge";
import { ViewModeToggle } from "@/components/view-mode-toggle";
import { ThemeToggle } from "@/components/theme-toggle";
import { SymbolSearch } from "@/components/symbol-search";

const PRIMARY = [
  { name: "Dashboard",       href: "/dashboard", icon: LayoutDashboard },
  { name: "Valuation",       href: "/valuation", icon: Calculator      },
  { name: "Screener",        href: "/screener",  icon: Filter          },
  { name: "Report Analysis", href: "/reports",   icon: FileText        },
] as const;

const MORE = [
  { name: "Knowledge Base", href: "/learn",           icon: BookOpen   },
  { name: "Spotlight",      href: "/recommendations", icon: Lightbulb  },
  { name: "Market Signals", href: "/signals",         icon: Activity   },
  { name: "Macro Analysis", href: "/macro",           icon: TrendingUp },
  { name: "Sector Hub",     href: "/sectors",         icon: Layers     },
  { name: "Watchlist",      href: "/watchlist",       icon: Star       },
] as const;

export function TopNav() {
  const pathname = usePathname();
  const router = useRouter();
  const [moreOpen, setMoreOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const moreRef = useRef<HTMLDivElement>(null);
  const profileRef = useRef<HTMLDivElement>(null);

  const [user, setUser] = useState<{ name?: string; email?: string; phone?: string; is_admin?: boolean } | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const res = await fetch("/api/auth/me", { credentials: "include" });
        if (res.ok) setUser(await res.json());
      } catch { /* ignore */ }
    })();
  }, []);

  // Close menus on route change.
  useEffect(() => { setMoreOpen(false); setProfileOpen(false); setMobileOpen(false); }, [pathname]);

  // Close dropdowns on outside click.
  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (moreRef.current && !moreRef.current.contains(e.target as Node)) setMoreOpen(false);
      if (profileRef.current && !profileRef.current.contains(e.target as Node)) setProfileOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  const logout = useCallback(async (e: React.MouseEvent) => {
    e.stopPropagation();
    try { await fetch("/api/auth/logout", { method: "POST", credentials: "include" }); } catch { /* ignore */ }
    localStorage.removeItem("era_token");
    localStorage.removeItem("user");
    router.push("/");
  }, [router]);

  const isActive = (href: string) => pathname === href || pathname.startsWith(href + "/");
  const moreActive = MORE.some((m) => isActive(m.href));

  const navLinkCls = (active: boolean) =>
    cn(
      "px-3 py-2 rounded-lg text-sm font-medium transition-colors whitespace-nowrap",
      active ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground",
    );

  return (
    <header className="sticky top-0 z-40 border-b border-border/50 bg-background/90 backdrop-blur-md">
      <div className="flex h-14 items-center gap-2 px-3 lg:px-5">
        {/* Brand */}
        <Link href="/" className="flex items-center shrink-0 hover:opacity-80 transition-opacity">
          <BrandLogo size="sm" />
        </Link>

        {/* Search — left side, right after the brand */}
        <div className="hidden lg:block w-64 ml-2">
          <SymbolSearch
            placeholder="Search NSE/BSE stock…"
            onSelect={(sym) => router.push(`/dashboard?ticker=${sym}`)}
          />
        </div>

        {/* Mobile hamburger */}
        <button
          onClick={() => setMobileOpen((o) => !o)}
          className="ml-auto lg:hidden rounded-lg p-2 hover:bg-muted/50 transition-colors"
          aria-label="Open menu"
        >
          {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
        </button>

        {/* Desktop primary nav — pushed to the right */}
        <nav className="hidden lg:flex items-center gap-1 ml-auto">
          {PRIMARY.map((item) => (
            <Link key={item.name} href={item.href} className={navLinkCls(isActive(item.href))}>
              {item.name}
            </Link>
          ))}

          {/* Broker Connect — disabled */}
          <span
            title="Coming soon"
            aria-disabled="true"
            className="px-3 py-2 rounded-lg text-sm font-medium text-muted-foreground/40 cursor-not-allowed select-none whitespace-nowrap inline-flex items-center gap-1.5"
          >
            Broker Connect
            <Badge variant="secondary" className="bg-secondary text-muted-foreground text-[10px] px-1.5">Soon</Badge>
          </span>

          {/* More dropdown */}
          <div className="relative" ref={moreRef}>
            <button
              onClick={() => setMoreOpen((o) => !o)}
              className={cn(navLinkCls(moreActive), "inline-flex items-center gap-1")}
              aria-expanded={moreOpen}
            >
              More <ChevronDown className={cn("h-4 w-4 transition-transform", moreOpen && "rotate-180")} />
            </button>
            {moreOpen && (
              <div className="absolute left-0 top-full mt-1 w-56 rounded-xl border border-border/60 bg-popover shadow-float p-1.5 z-50">
                {MORE.map((m) => (
                  <Link
                    key={m.name}
                    href={m.href}
                    className={cn(
                      "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors",
                      isActive(m.href) ? "bg-primary/10 text-primary" : "text-foreground hover:bg-secondary/60",
                    )}
                  >
                    <m.icon className="h-4 w-4 shrink-0" /> {m.name}
                  </Link>
                ))}
              </div>
            )}
          </div>
        </nav>

        {/* Right cluster — toggle + profile (nav strip sits just to its left) */}
        <div className="hidden lg:flex items-center gap-3 pl-3">
          <ViewModeToggle />

          {/* Profile menu */}
          <div className="relative" ref={profileRef}>
            <button
              onClick={() => setProfileOpen((o) => !o)}
              className="flex h-9 w-9 items-center justify-center rounded-full bg-primary/20 text-primary hover:bg-primary/30 transition-colors"
              aria-label="Account menu"
            >
              <User className="h-4 w-4" />
            </button>
            {profileOpen && (
              <div className="absolute right-0 top-full mt-1 w-60 rounded-xl border border-border/60 bg-popover shadow-float p-1.5 z-50">
                {user && (
                  <div className="px-3 py-2 border-b border-border/50 mb-1">
                    <p className="text-sm font-medium truncate">{user.name || "User"}</p>
                    <p className="text-xs text-muted-foreground truncate">{user.email || user.phone || ""}</p>
                  </div>
                )}
                <Link href="/dashboard/profile" className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm hover:bg-secondary/60">
                  <User className="h-4 w-4" /> Profile
                </Link>
                {user?.is_admin && (
                  <Link href="/admin/data-quality" className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm hover:bg-secondary/60">
                    <ShieldAlert className="h-4 w-4" /> Data Quality
                  </Link>
                )}
                {user?.is_admin && (
                  <Link href="/admin/completeness" className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm hover:bg-secondary/60">
                    <ClipboardCheck className="h-4 w-4" /> Completeness
                  </Link>
                )}
                <div className="px-1 py-1"><ThemeToggle /></div>
                <button onClick={logout} className="w-full flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-destructive hover:bg-destructive/10">
                  <LogOut className="h-4 w-4" /> Log out
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Mobile slide-down menu */}
      {mobileOpen && (
        <div className="lg:hidden border-t border-border/50 bg-background px-3 py-3 space-y-1">
          <div className="pb-2">
            <SymbolSearch
              placeholder="Search NSE/BSE stock…"
              onSelect={(sym) => { router.push(`/dashboard?ticker=${sym}`); setMobileOpen(false); }}
            />
          </div>
          {PRIMARY.map((item) => (
            <Link key={item.name} href={item.href} className={cn("flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium", isActive(item.href) ? "bg-primary/10 text-primary" : "text-muted-foreground")}>
              <item.icon className="h-5 w-5" /> {item.name}
            </Link>
          ))}
          <div className="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium text-muted-foreground/40">
            <Briefcase className="h-5 w-5" /> Broker Connect
            <Badge variant="secondary" className="ml-auto bg-secondary text-muted-foreground text-[10px] px-1.5">Soon</Badge>
          </div>
          <div className="pt-1 mt-1 border-t border-border/50">
            {MORE.map((m) => (
              <Link key={m.name} href={m.href} className={cn("flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium", isActive(m.href) ? "bg-primary/10 text-primary" : "text-muted-foreground")}>
                <m.icon className="h-5 w-5" /> {m.name}
              </Link>
            ))}
          </div>
          <div className="pt-2 mt-1 border-t border-border/50 flex items-center justify-end gap-2">
            {/* Simple/Pro is desktop & tablet only — phones are locked to Simple */}
            <span className="hidden sm:block mr-auto"><ViewModeToggle /></span>
            <button onClick={logout} className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-destructive hover:bg-destructive/10">
              <LogOut className="h-4 w-4" /> Log out
            </button>
          </div>
        </div>
      )}
    </header>
  );
}
