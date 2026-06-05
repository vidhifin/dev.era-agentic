"use client";

import { useEffect, useState } from "react";
import { useTheme } from "next-themes";
import { Moon, Sun } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * Theme switcher. Renders a sun/moon control that flips between the
 * light (default) and dark themes.
 *
 * Variants:
 *  - "sidebar" (default): full-width row with label, for the app sidebar.
 *    `collapsed` shrinks it to icon-only for the collapsed sidebar.
 *  - "icon": compact bordered icon button, for page headers / corners on
 *    the public pages (landing, signup, login).
 */
export function ThemeToggle({
  collapsed = false,
  variant = "sidebar",
  className,
}: {
  collapsed?: boolean;
  variant?: "sidebar" | "icon";
  className?: string;
}) {
  const { resolvedTheme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);

  // next-themes can only know the active theme on the client; render a
  // stable placeholder during SSR/first paint to avoid hydration mismatch.
  useEffect(() => setMounted(true), []);

  const isDark = resolvedTheme === "dark";
  const toggle = () => setTheme(isDark ? "light" : "dark");
  const label = isDark ? "Switch to light theme" : "Switch to dark theme";
  const Icon = mounted && isDark ? Sun : Moon;

  if (variant === "icon") {
    return (
      <button
        type="button"
        onClick={toggle}
        aria-label={label}
        title={label}
        className={cn(
          "inline-flex h-9 w-9 items-center justify-center rounded-lg border border-border/60 bg-background/40 text-muted-foreground backdrop-blur transition-all duration-200 hover:bg-secondary/60 hover:text-foreground",
          className
        )}
      >
        <Icon className="h-4 w-4 shrink-0" />
      </button>
    );
  }

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={label}
      title={label}
      className={cn(
        "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium text-muted-foreground transition-all duration-200 hover:bg-secondary/50 hover:text-foreground",
        collapsed ? "w-full justify-center px-2" : "w-full",
        className
      )}
    >
      <Icon className="h-5 w-5 shrink-0" />
      {!collapsed && (
        <span>{mounted && isDark ? "Light mode" : "Dark mode"}</span>
      )}
    </button>
  );
}
