"use client";

import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import {
  LayoutDashboard,
  Search,
  Filter,
  Layers,
  Bot,
  TrendingUp,
  ChevronLeft,
  ChevronRight,
  Star,
  Settings,
  Bell,
  Calculator,
  Briefcase,
  Newspaper,
  Activity,
  Lightbulb,
  FileText,
  BookOpen,
  User,
  LogOut,
  X,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { api } from "@/lib/api";
import { useRouter } from "next/navigation";
import { ThemeToggle } from "@/components/theme-toggle";

// Default watchlist tickers (static). Quotes are not available from the symbols
// endpoint, so the sidebar links to each ticker's dashboard.
const DEFAULT_WATCHLIST = ["TCS", "HDFCBANK", "INFY", "ICICIBANK", "BHARTIARTL"];

type SymbolHit = { symbol: string; name: string };

const navItems = [
  { name: "Dashboard",       href: "/dashboard",    icon: LayoutDashboard },
  { name: "News",            href: "/news",         icon: Newspaper       },
  { name: "Screener",        href: "/screener",     icon: Filter          },
  { name: "Sector Hub",      href: "/sectors",      icon: Layers          },
  { name: "AI Research",     href: "/ai-research",  icon: Bot             },
  { name: "Macro Analysis",  href: "/macro",        icon: TrendingUp      },
  { name: "Valuation",       href: "/valuation",    icon: Calculator      },
  { name: "Market Signals",  href: "/signals",      icon: Activity        },
  { name: "Recommendations", href: "/recommendations", icon: Lightbulb    },
  { name: "Report Analysis", href: "/reports",      icon: FileText        },
  { name: "Learn",           href: "/learn",        icon: BookOpen        },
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

  // Prevent body scroll when drawer is open
  useEffect(() => {
    if (typeof document === "undefined") return;
    document.body.style.overflow = mobileOpen ? "hidden" : "";
    return () => { document.body.style.overflow = ""; };
  }, [mobileOpen]);

  // ── Search ─────────────────────────────────────────────────────────────────
  const [searchQuery, setSearchQuery] = useState("");
  const [allSymbols, setAllSymbols] = useState<SymbolHit[]>([]);
  const router = useRouter();

  // Load the full NSE symbol list once for client-side search.
  useEffect(() => {
    let mounted = true;
    api
      .get<SymbolHit[]>("/api/symbols")
      .then((rows) => { if (mounted) setAllSymbols(rows); })
      .catch(() => { /* search degrades gracefully to no results */ });
    return () => { mounted = false; };
  }, []);

  const searchResults = (() => {
    const q = searchQuery.trim().toUpperCase();
    if (!q) return [];
    return allSymbols
      .filter((s) => s.symbol.toUpperCase().includes(q) || (s.name || "").toUpperCase().includes(q))
      .slice(0, 6);
  })();

  // ── Auth ─────────────────────────────────────────────────────────────────
  const [userProfile, setUserProfile] = useState<{ name?: string; email?: string; phone?: string } | null>(null);

  useEffect(() => {
    const fetchUser = async () => {
      const token = localStorage.getItem("era_token");
      if (!token) return;
      try {
        const res = await fetch("/api/auth/me", {
          headers: { Authorization: `Bearer ${token}` },
        });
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

  const handleLogout = (e: React.MouseEvent) => {
    e.stopPropagation();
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
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/20">
              <TrendingUp className="h-5 w-5 text-primary" />
            </div>
            <span className="text-lg font-semibold tracking-tight">
              ERA<span className="text-primary"> AI</span>
            </span>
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

      {/* Search */}
      {(!collapsed || isMobileDrawer) && (
        <div className="p-4 shrink-0">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              placeholder="Search NSE ticker…"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="pl-9 bg-secondary/50 border-border/50 focus:border-primary/50 focus:ring-primary/20"
            />
            {searchResults.length > 0 && (
              <div className="absolute left-0 right-0 top-full z-50 mt-1 overflow-hidden rounded-lg border border-border/50 bg-popover shadow-float">
                {searchResults.map((s) => (
                  <Link
                    key={s.symbol}
                    href={`/dashboard?ticker=${s.symbol}`}
                    onClick={() => setSearchQuery("")}
                    className="flex flex-col px-3 py-2 transition-colors hover:bg-secondary/50"
                  >
                    <span className="text-sm font-medium">{s.symbol}</span>
                    <span className="truncate text-xs text-muted-foreground">{s.name}</span>
                  </Link>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Navigation */}
      <nav className="flex-1 overflow-y-auto space-y-1 px-3 py-2">
        {navItems.map((item) => {
          const isActive = pathname === item.href;
          return (
            <Link
              key={item.name}
              href={item.href}
              className={cn(
                "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-all duration-200",
                isActive
                  ? "bg-primary/10 text-primary"
                  : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground",
                !isMobileDrawer && collapsed && "justify-center px-2"
              )}
            >
              <item.icon className={cn("h-5 w-5 shrink-0", isActive && "text-primary")} />
              {(!collapsed || isMobileDrawer) && (
                <>
                  <span>{item.name}</span>
                  {item.name === "AI Research" && (
                    <Badge
                      variant="secondary"
                      className="ml-auto bg-accent/20 text-accent text-[10px] px-1.5"
                    >
                      AI
                    </Badge>
                  )}
                </>
              )}
            </Link>
          );
        })}
      </nav>

      {/* Watchlist */}
      {(!collapsed || isMobileDrawer) && (
        <div className="border-t border-border/50 p-4 shrink-0">
          <div className="mb-3 flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Watchlist
            </span>
            <Star className="h-3.5 w-3.5 text-primary" />
          </div>
          <div className="space-y-1">
            {DEFAULT_WATCHLIST.slice(0, 4).map((ticker) => (
              <Link
                key={ticker}
                href={`/dashboard?ticker=${ticker}`}
                className="flex items-center justify-between rounded-md px-2 py-1.5 text-sm transition-colors hover:bg-secondary/50"
              >
                <span className="font-medium">{ticker}</span>
              </Link>
            ))}
          </div>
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
