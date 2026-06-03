"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Calculator,
  TrendingUp,
  AlertTriangle,
  FileSpreadsheet,
  Download,
  Search,
} from "lucide-react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip as RechartsTooltip,
  ResponsiveContainer,
  ReferenceLine,
  Cell,
} from "recharts";

export function ValuationView() {
  const [ticker, setTicker] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [errorMsg, setErrorMsg] = useState("");

  const handleRunValuation = async () => {
    if (!ticker) return;
    setIsSubmitting(true);
    setErrorMsg("");
    setResult(null);

    const API = process.env.NEXT_PUBLIC_API_URL || "";

    try {
      // Connecting to the backend
      const res = await fetch(`${API}/api/valuation`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ticker: ticker.toUpperCase(),
          use_local_db: true,
          risk_free_rate: 0.07,
          equity_risk_prem: 0.065,
          terminal_growth: 0.05,
        }),
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || data.detail || "Failed to fetch valuation");
      }
      setResult(data);
    } catch (e: any) {
      console.error(e);
      setErrorMsg(e.message || "An error occurred connecting to the server.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const getVerdictColor = (verdict: string) => {
    if (verdict.includes("UNDERVALUED")) return "bg-green-500/10 text-green-500 border-green-500/20";
    if (verdict.includes("OVERVALUED")) return "bg-destructive/10 text-destructive border-destructive/20";
    return "bg-yellow-500/10 text-yellow-500 border-yellow-500/20";
  };

  return (
    <div className="space-y-6 animate-fade-in">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <Calculator className="h-6 w-6 text-primary" />
          Equity Valuation Engine
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          DCF · EV/EBITDA · P/E · SOTP · NAV
        </p>
      </div>

      {/* Controls */}
      <div className="glass-card rounded-xl p-6 flex flex-wrap gap-4 items-end">
        <div className="space-y-2 flex-1 min-w-[200px]">
          <label className="text-xs font-semibold text-muted-foreground uppercase">NSE Ticker</label>
          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input
              value={ticker}
              onChange={(e) => setTicker(e.target.value)}
              placeholder="e.g. HDFCBANK, TCS"
              className="pl-9 bg-secondary/50 uppercase"
              onKeyDown={(e) => e.key === "Enter" && handleRunValuation()}
            />
          </div>
        </div>
        
        <div className="space-y-2 w-40">
          <label className="text-xs font-semibold text-muted-foreground uppercase">Company Type</label>
          <Select defaultValue="auto">
            <SelectTrigger className="bg-secondary/50">
              <SelectValue placeholder="Auto-Detect" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="auto">Auto-Detect</SelectItem>
              <SelectItem value="banks">Banks</SelectItem>
              <SelectItem value="manufacturing">Manufacturing</SelectItem>
            </SelectContent>
          </Select>
        </div>

        <div className="space-y-2 w-28">
          <label className="text-xs font-semibold text-muted-foreground uppercase">RFR (%)</label>
          <Input defaultValue="7.0" className="bg-secondary/50" type="number" />
        </div>

        <div className="space-y-2 w-28">
          <label className="text-xs font-semibold text-muted-foreground uppercase">ERP (%)</label>
          <Input defaultValue="6.5" className="bg-secondary/50" type="number" />
        </div>

        <div className="space-y-2 w-32">
          <label className="text-xs font-semibold text-muted-foreground uppercase">Term. Growth</label>
          <Input defaultValue="5.0" className="bg-secondary/50" type="number" />
        </div>

        <Button 
          onClick={handleRunValuation} 
          disabled={!ticker || isSubmitting}
          className="bg-primary hover:bg-primary/90 text-primary-foreground font-semibold px-8"
        >
          {isSubmitting ? (
            <span className="flex items-center gap-2">
              <div className="h-4 w-4 animate-spin rounded-full border-2 border-background border-t-transparent" />
              Running...
            </span>
          ) : (
            <span className="flex items-center gap-2">
              <TrendingUp className="h-4 w-4" />
              Run Valuation
            </span>
          )}
        </Button>
      </div>

      {errorMsg && (
        <div className="bg-destructive/10 text-destructive border border-destructive/20 rounded-xl p-4 flex items-center gap-3">
          <AlertTriangle className="h-5 w-5 flex-shrink-0" />
          <p className="text-sm font-medium">{errorMsg}</p>
        </div>
      )}

      {/* Results */}
      {result && (
        <div className="space-y-6 animate-fade-in-up">
          {/* Verdict Banner */}
          <div className={cn("rounded-xl border p-6 text-center", getVerdictColor(result.overall_verdict))}>
            <h2 className="text-2xl font-bold mb-2">
              {result.overall_verdict} — {result.company_name} ({result.ticker})
            </h2>
            <p className="opacity-80">
              IV Range ₹{result.iv_low.toLocaleString()} – ₹{result.iv_high.toLocaleString()} · 
              Avg IV ₹{result.iv_avg.toLocaleString()} · 
              {result.upside >= 0 ? "+" : ""}{result.upside.toFixed(1)}% upside · 
              {result.company_type} · {result.sector}
            </p>
          </div>

          <div className="grid lg:grid-cols-2 gap-6">
            {/* Chart */}
            <div className="glass-card rounded-xl p-6">
              <h3 className="text-lg font-semibold mb-6 flex items-center gap-2">
                <BarChart className="h-5 w-5 text-primary" />
                Intrinsic Value vs Current Price
              </h3>
              <div className="h-[300px]">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={result.models} margin={{ top: 20, right: 30, left: 20, bottom: 5 }}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="oklch(0.22 0.01 285)" />
                    <XAxis dataKey="method" axisLine={false} tickLine={false} tick={{fill: "oklch(0.55 0.01 285)", fontSize: 12}} />
                    <YAxis axisLine={false} tickLine={false} tick={{fill: "oklch(0.55 0.01 285)", fontSize: 12}} />
                    <RechartsTooltip 
                      cursor={{fill: "oklch(0.12 0.008 285)", opacity: 0.4}}
                      contentStyle={{ backgroundColor: "oklch(0.12 0.008 285)", border: "1px solid oklch(0.22 0.01 285)", borderRadius: "8px" }}
                      formatter={(value: number) => [`₹${value.toLocaleString()}`, "Intrinsic Value"]}
                    />
                    <ReferenceLine y={result.current_price} stroke="oklch(0.72 0.19 160)" strokeDasharray="3 3" />
                    <Bar dataKey="iv" radius={[4, 4, 0, 0]}>
                      {result.models.map((entry: any, index: number) => (
                        <Cell key={`cell-${index}`} fill={entry.upside > 0 ? "oklch(0.62 0.19 160)" : "oklch(0.62 0.19 25)"} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* Model Table */}
            <div className="glass-card rounded-xl p-6 overflow-hidden flex flex-col">
              <h3 className="text-lg font-semibold mb-6 flex items-center gap-2">
                <Calculator className="h-5 w-5 text-primary" />
                Valuation Models
              </h3>
              <div className="overflow-x-auto flex-1">
                <table className="w-full text-sm text-left">
                  <thead className="text-xs text-muted-foreground uppercase border-b border-border/50">
                    <tr>
                      <th className="px-4 py-3 font-semibold">Model</th>
                      <th className="px-4 py-3 font-semibold">Intrinsic Value</th>
                      <th className="px-4 py-3 font-semibold">Upside</th>
                      <th className="px-4 py-3 font-semibold">Verdict</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.models.map((m: any, i: number) => (
                      <tr key={i} className="border-b border-border/50 hover:bg-secondary/20 transition-colors">
                        <td className="px-4 py-4 font-medium">{m.method}</td>
                        <td className="px-4 py-4">₹{m.iv.toLocaleString()}</td>
                        <td className={cn("px-4 py-4 font-bold", m.upside >= 0 ? "text-green-500" : "text-destructive")}>
                          {m.upside > 0 ? "+" : ""}{m.upside.toFixed(1)}%
                        </td>
                        <td className="px-4 py-4">
                          <span className={cn("px-2 py-1 rounded-full text-xs font-semibold border", getVerdictColor(m.verdict))}>
                            {m.verdict}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
          
          <div className="flex justify-end pt-4">
             <Button variant="outline" className="gap-2">
               <Download className="h-4 w-4" />
               Download Excel Report
             </Button>
          </div>
        </div>
      )}
    </div>
  );
}
