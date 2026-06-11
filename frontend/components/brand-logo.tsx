import { Activity } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * Single source of truth for the Intrynsic brand mark — a green rounded square with
 * the Activity (pulse) icon, optionally followed by the "Intrynsic" wordmark.
 * Used by the marketing nav AND the app sidebar so they never drift, and it
 * matches the favicon (public/icon.svg / icon.png).
 */
export function BrandLogo({
  showText = true,
  size = "md",
  className,
}: {
  showText?: boolean;
  size?: "sm" | "md";
  className?: string;
}) {
  const box = size === "sm" ? "h-8 w-8" : "h-9 w-9";
  const text = size === "sm" ? "text-lg font-semibold" : "text-xl font-bold";
  return (
    <div className={cn("flex items-center gap-2", className)}>
      <div className={cn("relative flex items-center justify-center rounded-lg bg-primary/20", box)}>
        <Activity className="h-5 w-5 text-primary" />
        <div className="absolute inset-0 rounded-lg bg-primary/20 blur-sm" />
      </div>
      {showText && (
        <span className={cn("tracking-tight text-foreground", text)}>
          Intryns<span className="text-primary">ic</span>
        </span>
      )}
    </div>
  );
}
