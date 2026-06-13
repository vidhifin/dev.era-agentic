"use client";

import { cn } from "@/lib/utils";
import { TrendingUp, TrendingDown, Info } from "lucide-react";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";

interface MetricsCardProps {
  title: string;
  value: string | number;
  subtitle?: string;
  trend?: number;
  icon?: React.ReactNode;
  tooltip?: string;
  className?: string;
  delay?: number;
}

export function MetricsCard({
  title,
  value,
  subtitle,
  trend,
  icon,
  tooltip,
  className,
  delay = 0,
}: MetricsCardProps) {
  const isPositive = trend && trend >= 0;
  
  return (
    <div
      className={cn(
        "glass-card rounded-xl p-4 transition-all duration-300 hover:border-primary/30 lock-hover",
        `animate-fade-in-delay-${delay}`,
        className
      )}
      style={{ animationDelay: `${delay * 100}ms` }}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="text-[10px] font-medium uppercase tracking-wide leading-tight text-muted-foreground">
            {title}
          </span>
          {tooltip && (
            <TooltipProvider>
              <Tooltip>
                <TooltipTrigger className="shrink-0">
                  <Info className="h-3 w-3 text-muted-foreground/50" />
                </TooltipTrigger>
                <TooltipContent>
                  <p className="max-w-xs text-xs">{tooltip}</p>
                </TooltipContent>
              </Tooltip>
            </TooltipProvider>
          )}
        </div>
        {icon && <div className="shrink-0 text-primary/60">{icon}</div>}
      </div>
      
      <div className="mt-2 flex items-baseline gap-2">
        <span className="text-lg font-bold tracking-tight leading-tight">{value}</span>
        {trend !== undefined && (
          <div
            className={cn(
              "flex items-center gap-0.5 text-xs font-medium",
              isPositive ? "text-primary" : "text-destructive"
            )}
          >
            {isPositive ? (
              <TrendingUp className="h-3 w-3" />
            ) : (
              <TrendingDown className="h-3 w-3" />
            )}
            <span>
              {isPositive ? "+" : ""}
              {trend}%
            </span>
          </div>
        )}
      </div>
      
      {subtitle && (
        <p className="mt-1 text-xs text-muted-foreground">{subtitle}</p>
      )}
    </div>
  );
}
