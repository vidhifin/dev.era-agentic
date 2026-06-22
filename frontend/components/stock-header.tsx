"use client";

import { useState, useEffect } from "react";
import { cn } from "@/lib/utils";
import { useCountUp } from "@/hooks/useCountUp";
import { Badge } from "@/components/ui/badge";
import { TrendingUp, TrendingDown, Activity, Clock } from "lucide-react";

interface StockHeaderProps {
  ticker: string;
  name: string;
  sector: string;
  price: number;
  change: number;
  changePercent: number;
  volume: string;
  dayHigh: number;
  dayLow: number;
  exchange?: string;
}

export function StockHeader({
  ticker,
  name,
  sector,
  price: rawPrice,
  change: rawChange,
  changePercent: rawChangePercent,
  volume,
  dayHigh: rawDayHigh,
  dayLow: rawDayLow,
  exchange = "NSE",
}: StockHeaderProps) {
  // Coerce any null/undefined/NaN numeric fields to 0 so the header never crashes
  // on sparse data (e.g. illiquid BSE names with no day range or price).
  const num = (v: unknown) => (Number.isFinite(Number(v)) ? Number(v) : 0);
  const price = num(rawPrice);
  const change = num(rawChange);
  const changePercent = num(rawChangePercent);
  const dayHigh = num(rawDayHigh);
  const dayLow = num(rawDayLow);

  const isPositive = change >= 0;
  const animatedPrice = useCountUp(price);
  const [currentTime, setCurrentTime] = useState<string | null>(null);

  useEffect(() => {
    const updateTime = () => {
      setCurrentTime(
        new Date().toLocaleTimeString("en-IN", {
          hour: "2-digit",
          minute: "2-digit",
        })
      );
    };
    updateTime();
    const interval = setInterval(updateTime, 60000);
    return () => clearInterval(interval);
  }, []);

  return (
    <div key={ticker} className="glass-card rounded-xl p-6 animate-fade-in relative scan-on-load">
      <span className="lock-frame" aria-hidden="true" />
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        {/* Left section - Stock info */}
        <div className="flex items-start gap-4">
          <div className="flex h-14 w-14 items-center justify-center rounded-xl bg-primary/10 text-primary font-bold text-xl">
            {ticker.slice(0, 2)}
          </div>
          <div>
            <div className="flex items-center gap-3">
              <h1 className="text-2xl font-bold tracking-tight glitch-once">{ticker}</h1>
              <Badge
                variant="outline"
                className="border-border/50 text-muted-foreground text-xs"
              >
                {exchange}
              </Badge>
              <div className="flex items-center gap-1">
                <div className="h-2 w-2 rounded-full bg-emerald-500 text-emerald-500 animate-pulse-glow" />
                <span className="text-xs text-muted-foreground">Live</span>
              </div>
            </div>
            <p className="mt-0.5 text-sm text-muted-foreground">{name}</p>
            <p className="text-xs text-muted-foreground/70">{sector}</p>
          </div>
        </div>

        {/* Center section - Price */}
        <div className="flex items-baseline gap-4">
          <span className="text-3xl sm:text-4xl font-bold tracking-tight font-mono">
            ₹{animatedPrice.toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
          </span>
          <div
            className={cn(
              "flex items-center gap-1.5 rounded-lg px-3 py-1.5",
              isPositive
                ? "bg-primary/10 text-primary glow-profit"
                : "bg-destructive/10 text-destructive glow-loss"
            )}
          >
            {isPositive ? (
              <TrendingUp className="h-4 w-4" />
            ) : (
              <TrendingDown className="h-4 w-4" />
            )}
            <span className="font-semibold font-mono">
              {isPositive ? "+" : ""}
              {change.toFixed(1)} ({changePercent.toFixed(2)}%)
            </span>
          </div>
        </div>

        {/* Right section - Quick stats */}
        <div className="flex gap-6 text-sm">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-muted-foreground" />
            <div>
              <p className="text-xs text-muted-foreground">Volume</p>
              <p className="font-semibold font-mono">{volume}</p>
            </div>
          </div>
          <div className="hidden md:block">
            <p className="text-xs text-muted-foreground">Day Range</p>
            <div className="flex items-center gap-2">
              <span className="font-mono text-destructive/80">
                ₹{dayLow.toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
              </span>
              <div className="relative h-1.5 w-20 rounded-full bg-secondary">
                <div
                  className="absolute h-full rounded-full bg-gradient-to-r from-destructive/60 via-muted-foreground to-primary/60"
                  style={{
                    width: `${((price - dayLow) / (dayHigh - dayLow)) * 100}%`,
                  }}
                />
                <div
                  className="absolute top-1/2 h-3 w-1 -translate-y-1/2 rounded-full bg-foreground"
                  style={{
                    left: `${((price - dayLow) / (dayHigh - dayLow)) * 100}%`,
                  }}
                />
              </div>
              <span className="font-mono text-primary/80">
                ₹{dayHigh.toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
              </span>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-muted-foreground" />
            <div>
              <p className="text-xs text-muted-foreground">Last Updated</p>
              <p className="font-semibold text-xs">
                {currentTime ?? "--:--"}
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
