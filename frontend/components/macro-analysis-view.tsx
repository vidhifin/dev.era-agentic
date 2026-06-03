"use client";

import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { macroIndicators } from "@/lib/mock-data";
import {
  TrendingUp,
  TrendingDown,
  Activity,
  DollarSign,
  Percent,
  BarChart3,
  Globe,
  Building,
} from "lucide-react";
import {
  Line,
  LineChart,
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  Area,
  AreaChart,
} from "recharts";

const niftyData = [
  { date: "Jan", value: 21500 },
  { date: "Feb", value: 22100 },
  { date: "Mar", value: 21800 },
  { date: "Apr", value: 22500 },
  { date: "May", value: 23200 },
  { date: "Jun", value: 23800 },
  { date: "Jul", value: 24100 },
  { date: "Aug", value: 24500 },
  { date: "Sep", value: 24200 },
  { date: "Oct", value: 24000 },
  { date: "Nov", value: 24400 },
  { date: "Dec", value: 24823 },
];

const fiiData = [
  { month: "Jul", fii: -2500, dii: 3200 },
  { month: "Aug", fii: -1800, dii: 2900 },
  { month: "Sep", fii: -3200, dii: 4100 },
  { month: "Oct", fii: -4500, dii: 5200 },
  { month: "Nov", fii: -2100, dii: 3500 },
  { month: "Dec", fii: -1245, dii: 2800 },
];

const getIcon = (name: string) => {
  if (name.includes("Nifty") || name.includes("Sensex")) return BarChart3;
  if (name.includes("VIX")) return Activity;
  if (name.includes("USD") || name.includes("INR")) return DollarSign;
  if (name.includes("G-Sec") || name.includes("%")) return Percent;
  if (name.includes("FII")) return Globe;
  return Building;
};

export function MacroAnalysisView() {
  return (
    <div className="space-y-6 animate-fade-in">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold">Macro Analysis</h1>
        <p className="text-sm text-muted-foreground">
          Market-wide indicators and economic data
        </p>
      </div>

      {/* Key Indicators Grid */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {macroIndicators.map((indicator, index) => {
          const Icon = getIcon(indicator.name);
          return (
            <div
              key={indicator.name}
              className={cn(
                "glass-card rounded-xl p-5 transition-all duration-300 hover:border-primary/30",
                `animate-fade-in-delay-${Math.min(index, 4)}`
              )}
            >
              <div className="flex items-start justify-between">
                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-secondary/50">
                  <Icon className="h-5 w-5 text-muted-foreground" />
                </div>
                {indicator.change && (
                  <Badge
                    variant="outline"
                    className={cn(
                      "text-xs",
                      indicator.isPositive
                        ? "border-primary/30 text-primary"
                        : "border-destructive/30 text-destructive"
                    )}
                  >
                    {indicator.isPositive ? (
                      <TrendingUp className="h-3 w-3 mr-1" />
                    ) : (
                      <TrendingDown className="h-3 w-3 mr-1" />
                    )}
                    {indicator.change}
                  </Badge>
                )}
              </div>
              <p className="mt-3 text-sm text-muted-foreground">{indicator.name}</p>
              <p className="mt-1 text-2xl font-bold font-mono">{indicator.value}</p>
            </div>
          );
        })}
      </div>

      {/* Charts */}
      <div className="grid gap-6 lg:grid-cols-2">
        {/* Nifty 50 Chart */}
        <div className="glass-card rounded-xl p-6">
          <h3 className="text-lg font-semibold mb-4">Nifty 50 - YTD Performance</h3>
          <div className="h-[250px]">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={niftyData}>
                <defs>
                  <linearGradient id="niftyGradient" x1="0" y1="0" x2="0" y2="1">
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
                />
                <YAxis
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 12 }}
                  domain={["dataMin - 500", "dataMax + 500"]}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "oklch(0.12 0.008 285)",
                    border: "1px solid oklch(0.22 0.01 285)",
                    borderRadius: "8px",
                  }}
                  labelStyle={{ color: "oklch(0.95 0.01 285)" }}
                  formatter={(value: number) => [value.toLocaleString("en-IN"), "Nifty 50"]}
                />
                <Area
                  type="monotone"
                  dataKey="value"
                  stroke="oklch(0.72 0.19 160)"
                  strokeWidth={2}
                  fill="url(#niftyGradient)"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* FII/DII Flow Chart */}
        <div className="glass-card rounded-xl p-6">
          <h3 className="text-lg font-semibold mb-4">FII/DII Monthly Flows (₹ Cr)</h3>
          <div className="h-[250px]">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={fiiData}>
                <CartesianGrid
                  strokeDasharray="3 3"
                  stroke="oklch(0.22 0.01 285)"
                  vertical={false}
                />
                <XAxis
                  dataKey="month"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 12 }}
                />
                <YAxis
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "oklch(0.55 0.01 285)", fontSize: 12 }}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "oklch(0.12 0.008 285)",
                    border: "1px solid oklch(0.22 0.01 285)",
                    borderRadius: "8px",
                  }}
                  labelStyle={{ color: "oklch(0.95 0.01 285)" }}
                />
                <Line
                  type="monotone"
                  dataKey="fii"
                  name="FII"
                  stroke="oklch(0.65 0.22 15)"
                  strokeWidth={2}
                  dot={{ fill: "oklch(0.65 0.22 15)", strokeWidth: 0 }}
                />
                <Line
                  type="monotone"
                  dataKey="dii"
                  name="DII"
                  stroke="oklch(0.72 0.19 160)"
                  strokeWidth={2}
                  dot={{ fill: "oklch(0.72 0.19 160)", strokeWidth: 0 }}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-4 flex justify-center gap-6 text-sm">
            <div className="flex items-center gap-2">
              <div className="h-3 w-3 rounded-full bg-[oklch(0.65_0.22_15)]" />
              <span className="text-muted-foreground">FII (Foreign)</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="h-3 w-3 rounded-full bg-[oklch(0.72_0.19_160)]" />
              <span className="text-muted-foreground">DII (Domestic)</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
