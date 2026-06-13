"use client";

import { useViewMode } from "@/components/view-mode-provider";
import { cn } from "@/lib/utils";

/**
 * Slide-switch control for the global Simple / Pro view mode.
 * Drop into the top bar: <ViewModeToggle />
 */
export function ViewModeToggle({ className }: { className?: string }) {
  const { mode, setMode } = useViewMode();
  const simple = mode === "simple";

  return (
    <button
      type="button"
      role="switch"
      aria-checked={simple}
      aria-label={`View mode: ${simple ? "Simple" : "Pro"}. Switch to ${simple ? "Pro" : "Simple"}.`}
      title={simple ? "Switch to Pro view" : "Switch to Simple view"}
      onClick={() => setMode(simple ? "pro" : "simple")}
      className={cn(
        "relative inline-flex h-8 w-[136px] shrink-0 select-none items-center rounded-full border border-border/60 bg-secondary/40 text-[10px] font-semibold uppercase tracking-wider",
        className,
      )}
    >
      {/* sliding knob */}
      <span
        aria-hidden="true"
        className="absolute top-1 h-6 w-[64px] rounded-full bg-primary transition-[left] duration-300 ease-out"
        style={{ left: simple ? 4 : 68 }}
      />
      {/* labels */}
      <span className={cn("relative z-10 flex h-full w-1/2 items-center justify-center transition-colors", simple ? "text-primary-foreground" : "text-muted-foreground")}>
        Simple
      </span>
      <span className={cn("relative z-10 flex h-full w-1/2 items-center justify-center transition-colors", simple ? "text-muted-foreground" : "text-primary-foreground")}>
        Pro
      </span>
    </button>
  );
}
