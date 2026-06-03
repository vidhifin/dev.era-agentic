"use client";

import { useState } from "react";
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
  ShieldCheck,
  Newspaper,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { watchlist } from "@/lib/mock-data";

const navItems = [
  { name: "Dashboard", href: "/", icon: LayoutDashboard },
  { name: "News", href: "/news", icon: Newspaper },
  { name: "Screener", href: "/screener", icon: Filter },
  { name: "Sector Hub", href: "/sectors", icon: Layers },
  { name: "AI Research", href: "/ai-research", icon: Bot },
  { name: "Macro Analysis", href: "/macro", icon: TrendingUp },
  { name: "Valuation", href: "/valuation", icon: Calculator },
  { name: "Broker Connect", href: "/broker", icon: Briefcase },
  { name: "Admin", href: "/admin", icon: ShieldCheck },
];

export function AppSidebar() {
  const [collapsed, setCollapsed] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const pathname = usePathname();

  return (
    <aside
      className={cn(
        "fixed left-0 top-0 z-40 flex h-screen flex-col border-r border-border/50 bg-sidebar transition-all duration-300",
        collapsed ? "w-16" : "w-64"
      )}
    >
      {/* Logo */}
      <div className="flex h-16 items-center justify-between border-b border-border/50 px-4">
        {!collapsed && (
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/20">
              <TrendingUp className="h-5 w-5 text-primary" />
            </div>
            <span className="text-lg font-semibold tracking-tight">
              ERA<span className="text-primary"> AI</span>
            </span>
          </div>
        )}
        <Button
          variant="ghost"
          size="icon"
          onClick={() => setCollapsed(!collapsed)}
          className="h-8 w-8 shrink-0"
        >
          {collapsed ? (
            <ChevronRight className="h-4 w-4" />
          ) : (
            <ChevronLeft className="h-4 w-4" />
          )}
        </Button>
      </div>

      {/* Search */}
      {!collapsed && (
        <div className="p-4">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              placeholder="Search NSE ticker..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="pl-9 bg-secondary/50 border-border/50 focus:border-primary/50 focus:ring-primary/20"
            />
          </div>
        </div>
      )}

      {/* Navigation */}
      <nav className="flex-1 space-y-1 px-3 py-2">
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
                collapsed && "justify-center px-2"
              )}
            >
              <item.icon
                className={cn(
                  "h-5 w-5 shrink-0",
                  isActive && "text-primary"
                )}
              />
              {!collapsed && <span>{item.name}</span>}
              {!collapsed && item.name === "AI Research" && (
                <Badge
                  variant="secondary"
                  className="ml-auto bg-accent/20 text-accent text-[10px] px-1.5"
                >
                  AI
                </Badge>
              )}
            </Link>
          );
        })}
      </nav>

      {/* Watchlist */}
      {!collapsed && (
        <div className="border-t border-border/50 p-4">
          <div className="mb-3 flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Watchlist
            </span>
            <Star className="h-3.5 w-3.5 text-primary" />
          </div>
          <div className="space-y-1">
            {watchlist.slice(0, 4).map((stock) => (
              <Link
                key={stock.ticker}
                href={`/?ticker=${stock.ticker}`}
                className="flex items-center justify-between rounded-md px-2 py-1.5 text-sm transition-colors hover:bg-secondary/50"
              >
                <span className="font-medium">{stock.ticker}</span>
                <span
                  className={cn(
                    "text-xs font-mono",
                    stock.change >= 0 ? "text-primary" : "text-destructive"
                  )}
                >
                  {stock.change >= 0 ? "+" : ""}
                  {stock.change}%
                </span>
              </Link>
            ))}
          </div>
        </div>
      )}

      {/* Bottom actions */}
      <div className="border-t border-border/50 p-3">
        <div
          className={cn(
            "flex items-center gap-2",
            collapsed ? "flex-col" : "justify-between"
          )}
        >
          <Button variant="ghost" size="icon" className="h-8 w-8">
            <Bell className="h-4 w-4" />
          </Button>
          <Button variant="ghost" size="icon" className="h-8 w-8">
            <Settings className="h-4 w-4" />
          </Button>
        </div>
      </div>
    </aside>
  );
}
