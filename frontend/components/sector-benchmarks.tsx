"use client";

import {
  Radar,
  RadarChart,
  PolarGrid,
  PolarAngleAxis,
  PolarRadiusAxis,
  ResponsiveContainer,
  Legend,
  Tooltip,
  Bar,
  BarChart,
  XAxis,
  YAxis,
  CartesianGrid,
} from "recharts";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { sectorComparison } from "@/lib/mock-data";
import { TrendingUp, TrendingDown, Minus } from "lucide-react";

export function SectorBenchmarks() {
  const radarData = sectorComparison.metrics.map((metric, index) => ({
    metric,
    stock: sectorComparison.stock[index],
    sectorMedian: sectorComparison.sectorMedian[index],
    sectorBest: sectorComparison.sectorBest[index],
  }));

  const barData = sectorComparison.metrics.map((metric, index) => ({
    name: metric,
    RELIANCE: sectorComparison.stock[index],
    "Sector Median": sectorComparison.sectorMedian[index],
  }));

  const getComparison = (stock: number, median: number) => {
    const diff = ((stock - median) / median) * 100;
    if (Math.abs(diff) < 5) return { status: "inline", icon: Minus, color: "text-muted-foreground" };
    if (diff > 0) return { status: "above", icon: TrendingUp, color: "text-primary" };
    return { status: "below", icon: TrendingDown, color: "text-destructive" };
  };

  return (
    <div className="glass-card rounded-xl p-6 animate-fade-in-delay-4">
      <div className="mb-6">
        <h3 className="text-lg font-semibold">Sector Benchmarks</h3>
        <p className="text-sm text-muted-foreground">
          RELIANCE vs Oil & Gas Sector Performance
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Radar Chart */}
        <div className="rounded-lg border border-border/50 bg-secondary/20 p-4">
          <h4 className="text-sm font-medium mb-4">Multi-Factor Comparison</h4>
          <div className="h-[280px]">
            <ResponsiveContainer width="100%" height="100%">
              <RadarChart data={radarData}>
                <PolarGrid stroke="oklch(0.22 0.01 285)" />
                <PolarAngleAxis
                  dataKey="metric"
                  tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 10 }}
                />
                <PolarRadiusAxis
                  angle={30}
                  tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 10 }}
                />
                <Radar
                  name="RELIANCE"
                  dataKey="stock"
                  stroke="oklch(0.72 0.19 160)"
                  fill="oklch(0.72 0.19 160)"
                  fillOpacity={0.3}
                />
                <Radar
                  name="Sector Median"
                  dataKey="sectorMedian"
                  stroke="oklch(0.55 0.22 250)"
                  fill="oklch(0.55 0.22 250)"
                  fillOpacity={0.2}
                />
                <Legend
                  wrapperStyle={{ fontSize: "12px" }}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "oklch(0.12 0.008 285)",
                    border: "1px solid oklch(0.22 0.01 285)",
                    borderRadius: "8px",
                  }}
                  labelStyle={{ color: "oklch(0.95 0.01 285)" }}
                />
              </RadarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Bar Chart */}
        <div className="rounded-lg border border-border/50 bg-secondary/20 p-4">
          <h4 className="text-sm font-medium mb-4">Metric Breakdown</h4>
          <div className="h-[280px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={barData} layout="vertical">
                <CartesianGrid
                  strokeDasharray="3 3"
                  stroke="oklch(0.22 0.01 285)"
                  horizontal={false}
                />
                <XAxis
                  type="number"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 10 }}
                />
                <YAxis
                  dataKey="name"
                  type="category"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 10 }}
                  width={100}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "oklch(0.12 0.008 285)",
                    border: "1px solid oklch(0.22 0.01 285)",
                    borderRadius: "8px",
                  }}
                  labelStyle={{ color: "oklch(0.95 0.01 285)" }}
                />
                <Bar
                  dataKey="RELIANCE"
                  fill="oklch(0.72 0.19 160)"
                  radius={[0, 4, 4, 0]}
                />
                <Bar
                  dataKey="Sector Median"
                  fill="oklch(0.55 0.22 250)"
                  radius={[0, 4, 4, 0]}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Comparison Cards */}
      <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {sectorComparison.metrics.map((metric, index) => {
          const comparison = getComparison(
            sectorComparison.stock[index],
            sectorComparison.sectorMedian[index]
          );
          const Icon = comparison.icon;

          return (
            <div
              key={metric}
              className="rounded-lg border border-border/50 bg-secondary/20 p-3"
            >
              <p className="text-[10px] text-muted-foreground uppercase tracking-wider truncate">
                {metric}
              </p>
              <div className="mt-1 flex items-center justify-between">
                <span className="font-semibold font-mono">
                  {sectorComparison.stock[index]}
                </span>
                <div className={cn("flex items-center gap-1", comparison.color)}>
                  <Icon className="h-3 w-3" />
                  <Badge
                    variant="outline"
                    className={cn(
                      "text-[9px] border-current px-1",
                      comparison.color
                    )}
                  >
                    {comparison.status === "above"
                      ? "Above"
                      : comparison.status === "below"
                      ? "Below"
                      : "Inline"}
                  </Badge>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
