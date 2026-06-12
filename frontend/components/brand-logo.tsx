import { cn } from "@/lib/utils";

/**
 * Single source of truth for the Intrynsic brand mark — a self-contained tile:
 * near-black square, gold serif "I" (a column / caliper that reads as "measuring
 * intrinsic value") with a hollow gold "fair-value" node at its centre. Matches the
 * favicon (public/icon.svg / icon.png) and the standalone logo. Colours are fixed
 * (brand gold #E6A92B on #15140E) so the mark looks identical in light & dark mode.
 */
export function IntrynsicMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true" xmlns="http://www.w3.org/2000/svg">
      <rect width="24" height="24" rx="6" fill="#15140e" stroke="#e6a92b" strokeWidth="1.2" />
      <path d="M7 6h10M7 18h10M12 6v12" fill="none" stroke="#e6a92b" strokeWidth="2.2" strokeLinecap="round" />
      <circle cx="12" cy="12" r="2.5" fill="#15140e" stroke="#e6a92b" strokeWidth="1.5" />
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
      <IntrynsicMark className={box} />
      {showText && (
        <span className={cn("tracking-tight text-foreground", text)}>
          Intryns<span className="text-primary">ic</span>
        </span>
      )}
    </div>
  );
}
