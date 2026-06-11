import { cn } from "@/lib/utils";

/**
 * Single source of truth for the Intrynsic brand mark — a gold serif "I" (a column /
 * caliper that reads as "measuring intrinsic value") on a gold-tinted tile, followed
 * by the "Intrynsic" wordmark (the "ic" highlighted — it sits inside intr·ins·ic).
 * Used by the marketing nav AND the app sidebar so they never drift, and it matches
 * the favicon (public/icon.svg / icon.png).
 */
export function IntrynsicMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" className={className} aria-hidden="true">
      <path d="M7 5h10M7 19h10M12 5v14" />
    </svg>
  );
}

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
        <IntrynsicMark className="h-5 w-5 text-primary" />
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
