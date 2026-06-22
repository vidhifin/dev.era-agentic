"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import {
  LayoutDashboard,
  Filter,
  Layers,
  Bot,
  TrendingUp,
  ChevronLeft,
  ChevronRight,
  ChevronDown,
  Star,
  Settings,
  Bell,
  Calculator,
  Table2,
  Briefcase,
  Newspaper,
  Activity,
  Lightbulb,
  FileText,
  BookOpen,
  ShieldAlert,
  ClipboardCheck,
  Database,
  HardDrive,
  User,
  LogOut,
  X,
} from "lucide-react";
import { BrandLogo } from "@/components/brand-logo";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { api } from "@/lib/api";
import { useRouter } from "next/navigation";
import { ThemeToggle } from "@/components/theme-toggle";
import { SymbolSearch } from "@/components/symbol-search";

const navItems = [
  { name: "Dashboard",       href: "/dashboard",    icon: LayoutDashboard },
  { name: "Watchlist",       href: "/watchlist",    icon: Star            },
  { name: "News",            href: "/news",         icon: Newspaper       },
  { name: "Screener",        href: "/screener",     icon: Filter          },
  { name: "Sector Hub",      href: "/sectors",      icon: Layers          },
  { name: "ERA Research",    href: "/ai-research",  icon: Bot             },
  { name: "Macro Analysis",  href: "/macro",        icon: TrendingUp      },
  { name: "Valuation",       href: "/valuation",    icon: Calculator      },
  { name: "Financials",      href: "/financials",   icon: Table2          },
  { name: "Market Signals",  href: "/signals",      icon: Activity        },
  { name: "Spotlight",       href: "/recommendations", icon: Lightbulb    },
  { name: "Report Analysis", href: "/reports",      icon: FileText        },
  { name: "Knowledge Base",  href: "/learn",        icon: BookOpen        },
  { name: "Broker Connect",  href: "/broker",       icon: Briefcase       },
];

export function AppSidebar() {
  // ── Desktop collapse ────────────────────────────────────────────────────
  const [collapsed, setCollapsed] = useState(() => {
    if (typeof window === "undefined") return false;
    return localStorage.getItem("era_sidebar_collapsed") === "true";
  });

  const toggleCollapsed = useCallback(() => {
    const next = !collapsed;
    setCollapsed(next);
    localStorage.setItem("era_sidebar_collapsed", String(next));
    window.dispatchEvent(
      new StorageEvent("storage", {
        key: "era_sidebar_collapsed",
        newValue: String(next),
      })
    );
  }, [collapsed]);

  // ── Mobile drawer ───────────────────────────────────────────────────────
  const [mobileOpen, setMobileOpen] = useState(false);

  // Listen for hamburger button dispatched from the dashboard top bar
  useEffect(() => {
    const handler = () => setMobileOpen((o) => !o);
    window.addEventListener("era:toggle-sidebar", handler);
    return () => window.removeEventListener("era:toggle-sidebar", handler);
  }, []);

  // Close drawer on route change
  const pathname = usePathname();
  useEffect(() => { setMobileOpen(false); }, [pathname]);

  // Scroll the active nav link into view (the sidebar is scrollable; on a deep page
  // the highlighted link could be below the fold). Runs on route change.
  const activeLinkRef = useRef<HTMLAnchorElement | null>(null);
  useEffect(() => {
    activeLinkRef.current?.scrollIntoView({ block: "nearest" });
  }, [pathname]);

  // Prevent body scroll when drawer is open
  useEffect(() => {
    if (typeof document === "undefined") return;
    document.body.style.overflow = mobileOpen ? "hidden" : "";
    return () => { document.body.style.overflow = ""; };
  }, [mobileOpen]);

  const router = useRouter();

  // ── Watchlist widget: the user's DEFAULT list, with an indices fallback ──────
  const [wlStocks, setWlStocks] = useState<string[]>([]);
  const [indices, setIndices] = useState<
    { symbol: string; name: string; value: number; change_pct: number | null }[]
  >([]);
  const [wlOpen, setWlOpen] = useState<boolean>(() => {
    if (typeof window === "undefined") return true;
    return localStorage.getItem("era_wl_open") !== "false";
  });
  const toggleWl = useCallback(() => {
    setWlOpen((o) => {
      const next = !o;
      try { localStorage.setItem("era_wl_open", String(next)); } catch { /* ignore */ }
      return next;
    });
  }, []);

  const loadWatchlist = useCallback(async () => {
    try {
      const lists = await api.get<{ id: string; is_default?: boolean }[]>("/api/watchlists");
      const def = (Array.isArray(lists) && (lists.find((l) => l.is_default) || lists[0])) || null;
      if (def) {
        const d = await api.get<{ stocks: { symbol: string }[] }>(`/api/watchlists/${def.id}/stocks`);
        const syms = (d?.stocks || []).map((x) => x.symbol);
        setWlStocks(syms);
        if (syms.length) return;   // have stocks → indices not needed
      } else {
        setWlStocks([]);
      }
    } catch {
      setWlStocks([]);
    }
    // No list, or the default is empty → show headline indices instead.
    try {
      const idx = await api.get<typeof indices>("/api/indices/summary");
      setIndices(Array.isArray(idx) ? idx : []);
    } catch { /* ignore */ }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Load on mount + whenever the watchlist page signals a change (no refresh needed).
  useEffect(() => {
    loadWatchlist();
    const onChange = () => loadWatchlist();
    window.addEventListener("era:watchlists-changed", onChange);
    return () => window.removeEventListener("era:watchlists-changed", onChange);
  }, [loadWatchlist]);

  // ── Auth ─────────────────────────────────────────────────────────────────
  const [userProfile, setUserProfile] = useState<{ name?: string; email?: string; phone?: string; is_admin?: boolean; is_data_admin?: boolean } | null>(null);

  useEffect(() => {
    const fetchUser = async () => {
      try {
        // Auth is the httpOnly era_session cookie — sent automatically.
        const res = await fetch("/api/auth/me", { credentials: "include" });
        if (res.ok) {
          setUserProfile(await res.json());
        } else {
          localStorage.removeItem("era_token");
          localStorage.removeItem("user");
        }
      } catch { /* silently ignore */ }
    };
    fetchUser();
  }, []);

  const handleLogout = async (e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await fetch("/api/auth/logout", { method: "POST", credentials: "include" });
    } catch { /* ignore */ }
    localStorage.removeItem("era_token");
    localStorage.removeItem("user");
    router.push("/");
  };

  // ── Shared sidebar body ──────────────────────────────────────────────────
  // Used by both desktop (always shown) and mobile drawer
  const SidebarBody = ({ isMobileDrawer = false }: { isMobileDrawer?: boolean }) => (
    <>
      {/* Logo row */}
      <div className="flex h-16 items-center justify-between border-b border-border/50 px-4 shrink-0">
        {(!collapsed || isMobileDrawer) && (
          <Link
            href="/"
            className="flex items-center gap-2 hover:opacity-80 transition-opacity"
          >
            <BrandLogo size="sm" />
          </Link>
        )}
        {isMobileDrawer ? (
          <button
            onClick={() => setMobileOpen(false)}
            className="ml-auto flex h-8 w-8 items-center justify-center rounded-lg hover:bg-muted/50 transition-colors"
            aria-label="Close menu"
          >
            <X className="h-4 w-4" />
          </button>
        ) : (
          <Button
            variant="ghost"
            size="icon"
            onClick={toggleCollapsed}
            className="h-8 w-8 shrink-0"
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </Button>
        )}
      </div>

      {/* Search — keyboard-navigable, select-only stock picker */}
      {(!collapsed || isMobileDrawer) && (
        <div className="p-4 shrink-0">
          <SymbolSearch
            placeholder="Search NSE/BSE stock…"
            onSelect={(sym) => router.push(`/dashboard?ticker=${sym}`)}
          />
        </div>
      )}

      {/* Navigation */}
      <nav className="flex-1 overflow-y-auto space-y-1 px-3 py-2">
        {navItems.map((item) => {
          const isActive = pathname === item.href;
          // Broker Connect isn't wired yet — show it but don't let anyone navigate
          // into the (404) page; hover reveals "Coming soon".
          const comingSoon = item.name === "Broker Connect";
          const showLabels = !collapsed || isMobileDrawer;
          const inner = (
            <>
              <item.icon className={cn("h-5 w-5 shrink-0", isActive && "text-primary")} />
              {showLabels && (
                <>
                  <span>{item.name}</span>
                  {item.name === "ERA Research" && (
                    <Badge variant="secondary" className="ml-auto bg-accent/20 text-accent text-[10px] px-1.5">ERA</Badge>
                  )}
                  {comingSoon && (
                    <Badge variant="secondary" className="ml-auto bg-secondary text-muted-foreground text-[10px] px-1.5">Soon</Badge>
                  )}
                </>
              )}
            </>
          );

          if (comingSoon) {
            return (
              <div
                key={item.name}
                title="Coming soon"
                aria-disabled="true"
                className={cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium text-muted-foreground/50 cursor-not-allowed select-none",
                  !isMobileDrawer && collapsed && "justify-center px-2"
                )}
              >
                {inner}
              </div>
            );
          }

          return (
            <Link
              key={item.name}
              ref={isActive ? activeLinkRef : null}
              href={item.href}
              className={cn(
                "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-all duration-200",
                isActive
                  ? "bg-primary/10 text-primary"
                  : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground",
                !isMobileDrawer && collapsed && "justify-center px-2"
              )}
            >
              {inner}
            </Link>
          );
        })}

        {/* Admin-only — gated by /api/auth/me is_admin */}
        {userProfile?.is_admin && (
          <Link
            ref={pathname === "/admin/data-quality" ? activeLinkRef : null}
            href="/admin/data-quality"
            className={cn(
              "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-all duration-200",
              pathname === "/admin/data-quality"
                ? "bg-primary/10 text-primary"
                : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground",
              !isMobileDrawer && collapsed && "justify-center px-2"
            )}
          >
            <ShieldAlert className={cn("h-5 w-5 shrink-0", pathname === "/admin/data-quality" && "text-primary")} />
            {(!collapsed || isMobileDrawer) && (
              <>
                <span>Data Quality</span>
                <Badge variant="secondary" className="ml-auto bg-secondary text-muted-foreground text-[10px] px-1.5">Admin</Badge>
              </>
            )}
          </Link>
        )}

        {/* Completeness report — gated by /api/auth/me is_admin */}
        {userProfile?.is_admin && (
          <Link
            ref={pathname === "/admin/completeness" ? activeLinkRef : null}
            href="/admin/completeness"
            className={cn(
              "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-all duration-200",
              pathname === "/admin/completeness"
                ? "bg-primary/10 text-primary"
                : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground",
              !isMobileDrawer && collapsed && "justify-center px-2"
            )}
          >
            <ClipboardCheck className={cn("h-5 w-5 shrink-0", pathname === "/admin/completeness" && "text-primary")} />
            {(!collapsed || isMobileDrawer) && (
              <>
                <span>Completeness</span>
                <Badge variant="secondary" className="ml-auto bg-secondary text-muted-foreground text-[10px] px-1.5">Admin</Badge>
              </>
            )}
          </Link>
        )}

        {/* Data-Ops console — gated by /api/auth/me is_data_admin (admin ∪ data_admin) */}
        {userProfile?.is_data_admin && (
          <Link
            ref={pathname === "/admin/data-ops" ? activeLinkRef : null}
            href="/admin/data-ops"
            className={cn(
              "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-all duration-200",
              pathname === "/admin/data-ops"
                ? "bg-primary/10 text-primary"
                : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground",
              !isMobileDrawer && collapsed && "justify-center px-2"
            )}
          >
            <Database className={cn("h-5 w-5 shrink-0", pathname === "/admin/data-ops" && "text-primary")} />
            {(!collapsed || isMobileDrawer) && (
              <>
                <span>Data Ops</span>
                <Badge variant="secondary" className="ml-auto bg-secondary text-muted-foreground text-[10px] px-1.5">Admin</Badge>
              </>
            )}
          </Link>
        )}

        {/* Database & backups console — gated by /api/auth/me is_data_admin */}
        {userProfile?.is_data_admin && (
          <Link
            ref={pathname === "/admin/database" ? activeLinkRef : null}
            href="/admin/database"
            className={cn(
              "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-all duration-200",
              pathname === "/admin/database"
                ? "bg-primary/10 text-primary"
                : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground",
              !isMobileDrawer && collapsed && "justify-center px-2"
            )}
          >
            <HardDrive className={cn("h-5 w-5 shrink-0", pathname === "/admin/database" && "text-primary")} />
            {(!collapsed || isMobileDrawer) && (
              <>
                <span>Database</span>
                <Badge variant="secondary" className="ml-auto bg-secondary text-muted-foreground text-[10px] px-1.5">Admin</Badge>
              </>
            )}
          </Link>
        )}
      </nav>

      {/* Watchlist — default list (collapsible + scrollable); indices fallback */}
      {(!collapsed || isMobileDrawer) && (
        <div className="border-t border-border/50 p-4 shrink-0">
          <button
            onClick={toggleWl}
            className="mb-2 flex w-full items-center justify-between text-xs font-semibold uppercase tracking-wider text-muted-foreground hover:text-foreground transition-colors"
          >
            <span className="flex items-center gap-1.5">
              <Star className="h-3.5 w-3.5 text-primary" /> {wlStocks.length ? "Watchlist" : "Indices"}
            </span>
            <ChevronDown className={cn("h-4 w-4 transition-transform", !wlOpen && "-rotate-90")} />
          </button>
          {wlOpen && (
            <div className="space-y-0.5 max-h-56 overflow-y-auto pr-1">
              {wlStocks.length > 0 ? (
                wlStocks.map((sym) => (
                  <Link
                    key={sym}
                    href={`/dashboard?ticker=${sym}`}
                    className="flex items-center rounded-md px-2 py-1.5 text-sm transition-colors hover:bg-secondary/50"
                  >
                    <span className="font-medium">{sym}</span>
                  </Link>
                ))
              ) : indices.length > 0 ? (
                indices.map((ix) => (
                  <Link
                    key={ix.symbol}
                    href="/macro"
                    className="flex items-center justify-between rounded-md px-2 py-1.5 text-sm transition-colors hover:bg-secondary/50"
                  >
                    <span className="font-medium">{ix.name}</span>
                    <span className="flex items-baseline gap-1.5 font-mono text-xs">
                      <span>{ix.value?.toLocaleString("en-IN")}</span>
                      {ix.change_pct != null && (
                        <span className={ix.change_pct >= 0 ? "text-green-500" : "text-destructive"}>
                          {ix.change_pct >= 0 ? "+" : ""}{ix.change_pct}%
                        </span>
                      )}
                    </span>
                  </Link>
                ))
              ) : (
                <p className="px-2 py-1.5 text-xs text-muted-foreground">
                  No stocks yet — add some on the Watchlist page.
                </p>
              )}
            </div>
          )}
        </div>
      )}

      {/* Bottom: theme + profile */}
      <div className="border-t border-border/50 p-3 mt-auto space-y-2 shrink-0">
        <ThemeToggle collapsed={!isMobileDrawer && collapsed} />
        {userProfile ? (
          <div
            onClick={() => router.push("/dashboard/profile")}
            className={cn(
              "flex items-center gap-3 rounded-lg bg-secondary/30 p-2 cursor-pointer hover:bg-secondary/50 transition-colors",
              !isMobileDrawer && collapsed ? "justify-center" : "justify-between"
            )}
          >
            <div className="flex items-center gap-3">
              <div className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/20 text-primary shrink-0">
                <User className="h-4 w-4" />
              </div>
              {(!collapsed || isMobileDrawer) && (
                <div className="flex flex-col truncate max-w-[120px]">
                  <span className="text-sm font-medium truncate">
                    {userProfile.name || "User"}
                  </span>
                  <span className="text-xs text-muted-foreground truncate">
                    {userProfile.email || userProfile.phone || ""}
                  </span>
                </div>
              )}
            </div>
            {(!collapsed || isMobileDrawer) && (
              <Button
                variant="ghost"
                size="icon"
                className="h-8 w-8 shrink-0 text-muted-foreground hover:text-destructive"
                onClick={handleLogout}
              >
                <LogOut className="h-4 w-4" />
              </Button>
            )}
          </div>
        ) : (
          <div
            className={cn(
              "flex items-center gap-2",
              !isMobileDrawer && collapsed ? "flex-col" : "justify-between"
            )}
          >
            <Button variant="ghost" size="icon" className="h-8 w-8">
              <Bell className="h-4 w-4" />
            </Button>
            <Button variant="ghost" size="icon" className="h-8 w-8">
              <Settings className="h-4 w-4" />
            </Button>
          </div>
        )}
      </div>
    </>
  );

  return (
    <>
      {/* ── Desktop sidebar (hidden on mobile) ───────────────────────────── */}
      <aside
        className={cn(
          "fixed left-0 top-0 z-40 hidden lg:flex h-screen flex-col border-r border-border/50 bg-sidebar shadow-premium transition-all duration-300",
          collapsed ? "w-16" : "w-64"
        )}
      >
        {SidebarBody({})}
      </aside>

      {/* ── Mobile: backdrop + slide-in drawer ───────────────────────────── */}
      {/* Backdrop */}
      <div
        className={cn(
          "fixed inset-0 z-40 bg-background/70 backdrop-blur-sm transition-opacity duration-300 lg:hidden",
          mobileOpen ? "opacity-100 pointer-events-auto" : "opacity-0 pointer-events-none"
        )}
        onClick={() => setMobileOpen(false)}
        aria-hidden="true"
      />

      {/* Drawer panel */}
      <aside
        className={cn(
          "fixed left-0 top-0 z-50 flex h-screen w-72 flex-col border-r border-border/50 bg-sidebar shadow-float transition-transform duration-300 ease-in-out lg:hidden",
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        )}
        aria-label="Navigation menu"
        aria-hidden={!mobileOpen}
      >
        {SidebarBody({ isMobileDrawer: true })}
      </aside>
    </>
  );
}
