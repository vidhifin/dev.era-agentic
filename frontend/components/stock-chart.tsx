"use client";

import { useState, useMemo } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  Line,
  LineChart,
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { priceHistory } from "@/lib/mock-data";

const timeRanges = ["1D", "1W", "1M", "3M", "1Y", "5Y", "MAX"];

export function StockChart({ data }: { data?: any[] }) {
  const [activeRange, setActiveRange] = useState("1Y");
  const [activeChart, setActiveChart] = useState<"price" | "eps" | "pe">("price");
  
  const chartData = useMemo(() => {
    const rawData = data || priceHistory;
    if (!rawData || rawData.length === 0) return [];
    
    // Sort chronologically
    const sorted = [...rawData].sort((a, b) => new Date(a.date).getTime() - new Date(b.date).getTime());
    const lastDate = new Date(sorted[sorted.length - 1].date);
    
    const filterDate = new Date(lastDate);
    switch (activeRange) {
      case "1D":
        filterDate.setDate(filterDate.getDate() - 1);
        break;
      case "1W":
        filterDate.setDate(filterDate.getDate() - 7);
        break;
      case "1M":
        filterDate.setMonth(filterDate.getMonth() - 1);
        break;
      case "3M":
        filterDate.setMonth(filterDate.getMonth() - 3);
        break;
      case "1Y":
        filterDate.setFullYear(filterDate.getFullYear() - 1);
        break;
      case "5Y":
        filterDate.setFullYear(filterDate.getFullYear() - 5);
        break;
      case "MAX":
      default:
        return sorted;
    }
    
    let filtered = sorted.filter(d => new Date(d.date) >= filterDate);
    // Fallback if data is sparse (e.g. missing daily points)
    if (filtered.length < 2 && sorted.length >= 2) {
      filtered = sorted.slice(-10);
    }
    return filtered;
  }, [data, activeRange]);

  const formatXAxis = (val: string) => {
    if (!val || val.length < 10) return val;
    const d = new Date(val);
    if (activeRange === "1D" || activeRange === "1W" || activeRange === "1M" || activeRange === "3M") {
      return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
    }
    return d.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
  };

  return (
    <div className="glass-card rounded-xl p-6 animate-fade-in-delay-1">
      {/* Header */}
      <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 className="text-lg font-semibold">Price & Fundamentals</h3>
          <p className="text-sm text-muted-foreground">
            Historical performance overview
          </p>
        </div>
        
        {/* Time range selector */}
        <div className="flex gap-1 rounded-lg bg-secondary/50 p-1">
          {timeRanges.map((range) => (
            <Button
              key={range}
              variant="ghost"
              size="sm"
              onClick={() => setActiveRange(range)}
              className={cn(
                "h-7 px-3 text-xs font-medium transition-all",
                activeRange === range
                  ? "bg-primary/20 text-primary"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              {range}
            </Button>
          ))}
        </div>
      </div>

      {/* Chart type tabs */}
      <div className="mb-4 flex gap-4 border-b border-border/50">
        {[
          { id: "price", label: "Price", color: "primary" },
          { id: "eps", label: "EPS", color: "chart-2" },
          { id: "pe", label: "P/E Ratio", color: "chart-3" },
        ].map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveChart(tab.id as "price" | "eps" | "pe")}
            className={cn(
              "relative pb-3 text-sm font-medium transition-colors",
              activeChart === tab.id
                ? "text-foreground"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            {tab.label}
            {activeChart === tab.id && (
              <span className="absolute bottom-0 left-0 h-0.5 w-full rounded-full bg-primary" />
            )}
          </button>
        ))}
      </div>

      {/* Charts */}
      <div className="h-[300px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          {activeChart === "price" ? (
            <AreaChart data={chartData}>
              <defs>
                <linearGradient id="priceGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="oklch(0.72 0.19 160)" stopOpacity={0.3} />
                  <stop offset="100%" stopColor="oklch(0.72 0.19 160)" stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid
                strokeDasharray="3 3"
                stroke="oklch(0.22 0.01 285)"
                vertical={false}
              />
              <XAxis
                dataKey="date"
                axisLine={false}
                tickLine={false}
                tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 12 }}
                tickFormatter={formatXAxis}
              />
              <YAxis
                axisLine={false}
                tickLine={false}
                tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 12 }}
                tickFormatter={(value) => `₹${value}`}
                domain={["dataMin - 100", "dataMax + 100"]}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: "oklch(0.12 0.008 285)",
                  border: "1px solid oklch(0.22 0.01 285)",
                  borderRadius: "8px",
                  boxShadow: "0 4px 20px oklch(0 0 0 / 0.3)",
                }}
                labelStyle={{ color: "oklch(0.95 0.01 285)" }}
                itemStyle={{ color: "oklch(0.72 0.19 160)" }}
                formatter={(value: number) => [`₹${value.toLocaleString("en-IN")}`, "Price"]}
              />
              <Area
                type="monotone"
                dataKey="price"
                stroke="oklch(0.72 0.19 160)"
                strokeWidth={2}
                fill="url(#priceGradient)"
              />
            </AreaChart>
          ) : activeChart === "eps" ? (
            <BarChart data={chartData}>
              <CartesianGrid
                strokeDasharray="3 3"
                stroke="oklch(0.22 0.01 285)"
                vertical={false}
              />
              <XAxis
                dataKey="date"
                axisLine={false}
                tickLine={false}
                tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 12 }}
                tickFormatter={formatXAxis}
              />
              <YAxis
                axisLine={false}
                tickLine={false}
                tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 12 }}
                tickFormatter={(value) => `₹${value}`}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: "oklch(0.12 0.008 285)",
                  border: "1px solid oklch(0.22 0.01 285)",
                  borderRadius: "8px",
                  boxShadow: "0 4px 20px oklch(0 0 0 / 0.3)",
                }}
                labelStyle={{ color: "oklch(0.95 0.01 285)" }}
                formatter={(value: number) => [`₹${value}`, "EPS"]}
              />
              <Bar
                dataKey="eps"
                fill="oklch(0.55 0.22 250)"
                radius={[4, 4, 0, 0]}
              />
            </BarChart>
          ) : (
            <LineChart data={chartData}>
              <CartesianGrid
                strokeDasharray="3 3"
                stroke="oklch(0.22 0.01 285)"
                vertical={false}
              />
              <XAxis
                dataKey="date"
                axisLine={false}
                tickLine={false}
                tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 12 }}
                tickFormatter={formatXAxis}
              />
              <YAxis
                axisLine={false}
                tickLine={false}
                tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 12 }}
                tickFormatter={(value) => `${value}x`}
                domain={["dataMin - 1", "dataMax + 1"]}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: "oklch(0.12 0.008 285)",
                  border: "1px solid oklch(0.22 0.01 285)",
                  borderRadius: "8px",
                  boxShadow: "0 4px 20px oklch(0 0 0 / 0.3)",
                }}
                labelStyle={{ color: "oklch(0.95 0.01 285)" }}
                formatter={(value: number) => [`${value}x`, "P/E Ratio"]}
              />
              <Line
                type="monotone"
                dataKey="pe"
                stroke="oklch(0.65 0.22 15)"
                strokeWidth={2}
                dot={{ fill: "oklch(0.65 0.22 15)", strokeWidth: 0 }}
              />
            </LineChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}
