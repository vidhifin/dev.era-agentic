"use client";

import { useState, useEffect } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Briefcase, Link as LinkIcon, RefreshCw, CheckCircle2, TrendingUp, TrendingDown, PieChart, AlertTriangle } from "lucide-react";
import {
  PieChart as RechartsPieChart,
  Pie,
  Cell,
  Tooltip as RechartsTooltip,
  ResponsiveContainer,
  Legend
} from "recharts";

const COLORS = ["oklch(0.65 0.22 15)", "oklch(0.80 0.155 82)", "oklch(0.7 0.1 200)", "oklch(0.6 0.15 45)", "oklch(0.4 0.05 285)"];

export function BrokerView() {
  const [isConnected, setIsConnected] = useState(false);
  const [isConnecting, setIsConnecting] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState("");
  const [portfolioData, setPortfolioData] = useState<any>(null);

  const API = process.env.NEXT_PUBLIC_API_URL || "";

  useEffect(() => {
    checkStatus();
  }, []);

  const checkStatus = async () => {
    setIsLoading(true);
    setErrorMsg("");
    try {
      const res = await fetch(`${API}/api/portfolio/status`);
      const data = await res.json();
      setIsConnected(!!data.connected);
      if (data.connected) {
        await fetchHoldings();
      }
    } catch (e: any) {
      console.error(e);
      setErrorMsg("Failed to connect to the backend server. Make sure it is running.");
      setIsConnected(false);
    } finally {
      setIsLoading(false);
    }
  };

  const fetchHoldings = async () => {
    setIsConnecting(true);
    setErrorMsg("");
    try {
      const res = await fetch(`${API}/api/portfolio/holdings`);
      const data = await res.json();
      if (data.connected) {
        setPortfolioData(data);
      } else {
        setIsConnected(false);
        setErrorMsg(data.error || "Failed to fetch holdings.");
      }
    } catch (e: any) {
      console.error(e);
      setErrorMsg("Failed to fetch holdings from the backend.");
    } finally {
      setIsConnecting(false);
    }
  };

  const handleRefresh = () => {
    fetchHoldings();
  };

  // Convert the sector_allocation object into an array for Recharts
  const sectorData = portfolioData?.sector_allocation
    ? Object.entries(portfolioData.sector_allocation).map(([name, value]) => ({ name, value }))
    : [];

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Briefcase className="h-6 w-6 text-primary" />
            Broker Connect
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Sync your portfolio from Zerodha Kite securely.
          </p>
        </div>
        
        {!isConnected ? (
          <Button
            disabled
            title="Coming soon"
            className="font-semibold opacity-60 cursor-not-allowed"
          >
            <span className="flex items-center gap-2">
              <LinkIcon className="h-4 w-4" /> Connect Zerodha · Coming soon
            </span>
          </Button>
        ) : (
          <div className="flex items-center gap-4">
            <span className="flex items-center gap-2 text-sm font-semibold text-green-500 bg-green-500/10 px-3 py-1.5 rounded-full border border-green-500/20">
              <CheckCircle2 className="h-4 w-4" /> Connected to Zerodha
            </span>
            <Button variant="outline" size="icon" className="h-8 w-8" onClick={handleRefresh} disabled={isConnecting}>
              <RefreshCw className={cn("h-4 w-4 text-muted-foreground", isConnecting && "animate-spin")} />
            </Button>
          </div>
        )}
      </div>

      {errorMsg && (
        <div className="bg-destructive/10 text-destructive border border-destructive/20 rounded-xl p-4 flex items-center gap-3">
          <AlertTriangle className="h-5 w-5 flex-shrink-0" />
          <p className="text-sm font-medium">{errorMsg}</p>
        </div>
      )}

      {isLoading ? (
        <div className="flex flex-col items-center justify-center min-h-[400px] border-dashed border-2 rounded-xl border-border/50">
          <RefreshCw className="h-10 w-10 text-primary animate-spin mb-4" />
          <p className="text-muted-foreground">Checking broker connection...</p>
        </div>
      ) : !isConnected ? (
        <div className="glass-card rounded-xl p-5 sm:p-12 text-center flex flex-col items-center justify-center min-h-[400px] border-dashed border-2">
          <div className="h-20 w-20 bg-secondary rounded-full flex items-center justify-center mb-6">
            <LinkIcon className="h-10 w-10 text-muted-foreground" />
          </div>
          <span className="mb-4 inline-flex items-center gap-1.5 rounded-full border border-primary/30 bg-primary/10 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-primary">
            Coming soon
          </span>
          <h3 className="text-xl font-bold mb-2">Broker sync is on the way</h3>
          <p className="text-muted-foreground max-w-md mx-auto mb-8">
            Soon you&apos;ll be able to connect your Zerodha account to unlock personalized Intrynsic intelligence over your actual holdings, live P&amp;L tracking, and bespoke sector analysis. We&apos;re putting the finishing touches on it.
          </p>
          <Button disabled title="Coming soon" className="font-semibold opacity-60 cursor-not-allowed">
            Connect Zerodha via Kite Connect · Coming soon
          </Button>
        </div>
      ) : portfolioData && (
        <div className="space-y-6 animate-fade-in-up">
          {/* Portfolio Stats */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="glass-card rounded-xl p-5">
              <p className="text-sm text-muted-foreground font-medium uppercase tracking-wider mb-1">Current Value</p>
              <h3 className="text-2xl font-bold">₹{portfolioData.summary?.total_current?.toLocaleString()}</h3>
            </div>
            <div className="glass-card rounded-xl p-5">
              <p className="text-sm text-muted-foreground font-medium uppercase tracking-wider mb-1">Total Invested</p>
              <h3 className="text-2xl font-bold">₹{portfolioData.summary?.total_invested?.toLocaleString()}</h3>
            </div>
            <div className="glass-card rounded-xl p-5">
              <p className="text-sm text-muted-foreground font-medium uppercase tracking-wider mb-1">Total P&L</p>
              <div className="flex items-end gap-2">
                <h3 className={cn("text-2xl font-bold", portfolioData.summary?.total_pnl >= 0 ? "text-green-500" : "text-destructive")}>
                  {portfolioData.summary?.total_pnl > 0 ? "+" : ""}₹{portfolioData.summary?.total_pnl?.toLocaleString()}
                </h3>
                <span className={cn("text-sm font-semibold mb-1", portfolioData.summary?.total_pnl >= 0 ? "text-green-500" : "text-destructive")}>
                  ({portfolioData.summary?.total_pnl > 0 ? "+" : ""}{portfolioData.summary?.total_pnl_pct?.toFixed(2)}%)
                </span>
              </div>
            </div>
            <div className="glass-card rounded-xl p-5">
              <p className="text-sm text-muted-foreground font-medium uppercase tracking-wider mb-1">Total Holdings</p>
              <h3 className="text-2xl font-bold">{portfolioData.summary?.count}</h3>
            </div>
          </div>

          <div className="grid lg:grid-cols-3 gap-6">
            {/* Holdings Table */}
            <div className="glass-card rounded-xl p-6 lg:col-span-2 overflow-hidden flex flex-col">
              <h3 className="text-lg font-semibold mb-4 flex items-center gap-2">
                <Briefcase className="h-5 w-5 text-primary" />
                Current Holdings
              </h3>
              <div className="overflow-x-auto flex-1">
                <table className="w-full text-sm text-left">
                  <thead className="text-xs text-muted-foreground uppercase border-b border-border/50">
                    <tr>
                      <th className="px-4 py-3 font-semibold">Ticker</th>
                      <th className="px-4 py-3 font-semibold text-right">Qty</th>
                      <th className="px-4 py-3 font-semibold text-right">Avg Price</th>
                      <th className="px-4 py-3 font-semibold text-right">LTP</th>
                      <th className="px-4 py-3 font-semibold text-right">Value</th>
                      <th className="px-4 py-3 font-semibold text-right">P&L</th>
                    </tr>
                  </thead>
                  <tbody>
                    {portfolioData.holdings?.map((h: any, i: number) => (
                      <tr key={i} className="border-b border-border/50 hover:bg-secondary/20 transition-colors">
                        <td className="px-4 py-3">
                          <div className="font-bold text-primary">{h.symbol}</div>
                          <div className="text-xs text-muted-foreground truncate max-w-[150px]" title={h.name}>{h.name}</div>
                        </td>
                        <td className="px-4 py-3 text-right">{h.quantity}</td>
                        <td className="px-4 py-3 text-right">₹{h.avg_price?.toLocaleString()}</td>
                        <td className="px-4 py-3 text-right font-medium">₹{h.current_price?.toLocaleString()}</td>
                        <td className="px-4 py-3 text-right font-semibold">₹{h.current_value?.toLocaleString()}</td>
                        <td className={cn("px-4 py-3 text-right font-bold", h.pnl >= 0 ? "text-green-500" : "text-destructive")}>
                          <div className="flex flex-col items-end">
                            <span>{h.pnl > 0 ? "+" : ""}₹{h.pnl?.toLocaleString()}</span>
                            <span className="text-xs opacity-80">{h.pnl > 0 ? "+" : ""}{h.pnl_pct?.toFixed(2)}%</span>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Sector Allocation */}
            <div className="glass-card rounded-xl p-6 flex flex-col">
              <h3 className="text-lg font-semibold mb-4 flex items-center gap-2">
                <PieChart className="h-5 w-5 text-primary" />
                Sector Allocation
              </h3>
              <div className="flex-1 min-h-[250px]">
                {sectorData.length > 0 ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <RechartsPieChart>
                      <Pie
                        data={sectorData}
                        cx="50%"
                        cy="45%"
                        innerRadius={60}
                        outerRadius={90}
                        paddingAngle={2}
                        dataKey="value"
                        stroke="none"
                      >
                        {sectorData.map((entry: any, index: number) => (
                          <Cell key={`cell-${index}`} fill={COLORS[index % COLORS.length]} />
                        ))}
                      </Pie>
                      <RechartsTooltip 
                        contentStyle={{ backgroundColor: "oklch(0.12 0.008 285)", border: "1px solid oklch(0.22 0.01 285)", borderRadius: "8px" }}
                        formatter={(value: number) => [`${value}%`, "Allocation"]}
                      />
                      <Legend verticalAlign="bottom" height={36} wrapperStyle={{ fontSize: '12px' }}/>
                    </RechartsPieChart>
                  </ResponsiveContainer>
                ) : (
                  <div className="flex items-center justify-center h-full text-muted-foreground text-sm">
                    No sector data available
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
