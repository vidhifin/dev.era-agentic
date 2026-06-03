"use client";

import { cn } from "@/lib/utils";
import { macroIndicators } from "@/lib/mock-data";
import { TrendingUp, TrendingDown, Activity } from "lucide-react";

export function MacroTicker() {
  return (
    <div className="glass border-b border-border/50 overflow-hidden">
      <div className="flex animate-marquee gap-8 px-4 py-2 whitespace-nowrap">
        {[...macroIndicators, ...macroIndicators].map((indicator, index) => (
          <div
            key={`${indicator.name}-${index}`}
            className="flex items-center gap-3 text-sm"
          >
            <Activity className="h-3.5 w-3.5 text-muted-foreground" />
            <span className="text-muted-foreground">{indicator.name}</span>
            <span className="font-semibold font-mono">{indicator.value}</span>
            {indicator.change && (
              <span
                className={cn(
                  "flex items-center gap-0.5 text-xs font-medium",
                  indicator.isPositive ? "text-primary" : "text-destructive"
                )}
              >
                {indicator.isPositive ? (
                  <TrendingUp className="h-3 w-3" />
                ) : (
                  <TrendingDown className="h-3 w-3" />
                )}
                {indicator.change}
              </span>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

// Add marquee animation to globals.css if not present
