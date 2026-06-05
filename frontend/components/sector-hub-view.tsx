"use client";

import Link from "next/link";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import {
  Bar,
  BarChart,
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
  Cell,
  CartesianGrid,
} from "recharts";
import { TrendingUp, TrendingDown, Building2, ArrowRight, Library } from "lucide-react";
import { useEffect, useState, useRef } from "react";
import { SectorDetailView } from "@/components/sector-detail-view";

interface SectorData {
  sector: string;
  slug: string;
  company_count: number;
  avgPE: number;
  ytdReturn: number;
}

export function SectorHubView() {
  const [sectors, setSectors] = useState<SectorData[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedSector, setSelectedSector] = useState<string | null>(null);
  const detailRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    async function fetchSectors() {
      try {
        const res = await fetch("/api/sector-hub/sectors");
        const data = await res.json();
        if (data.sectors) {
          // Sort by YTD return for the chart
          setSectors(data.sectors.sort((a: SectorData, b: SectorData) => b.ytdReturn - a.ytdReturn));
        }
      } catch (err) {
        console.error("Failed to fetch sectors", err);
      } finally {
        setLoading(false);
      }
    }
    fetchSectors();
  }, []);

  if (loading) {
    return (
      <div className="space-y-6 animate-pulse">
        <div className="h-20 bg-primary/5 rounded-xl"></div>
        <div className="h-[300px] bg-primary/5 rounded-xl"></div>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {[...Array(6)].map((_, i) => (
            <div key={i} className="h-40 bg-primary/5 rounded-xl"></div>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold">Sector Hub</h1>
        <p className="text-sm text-muted-foreground">
          Sector-wise market analysis and performance
        </p>
      </div>

      {/* Sector Performance Chart */}
      <div className="glass-card rounded-xl p-6 shadow-md border-primary/10">
        <h3 className="text-lg font-semibold mb-6 flex items-center gap-2">
          <TrendingUp className="h-5 w-5 text-primary" />
          YTD Sector Hub Return
        </h3>
        <div className="h-[550px] mt-4">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={sectors.slice(0, 15)} layout="vertical" margin={{ left: 10, right: 30, top: 10, bottom: 10 }}>
              <defs>
                <linearGradient id="colorPos" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor="#10b981" stopOpacity={0.8} />
                  <stop offset="100%" stopColor="#34d399" stopOpacity={1} />
                </linearGradient>
                <linearGradient id="colorNeg" x1="1" y1="0" x2="0" y2="0">
                  <stop offset="0%" stopColor="#f43f5e" stopOpacity={0.8} />
                  <stop offset="100%" stopColor="#fb7185" stopOpacity={1} />
                </linearGradient>
              </defs>
              <CartesianGrid horizontal={false} stroke="var(--border)" strokeDasharray="4 4" opacity={0.4} />
              <XAxis
                type="number"
                axisLine={false}
                tickLine={false}
                tick={{ fill: "var(--muted-foreground)", fontSize: 12, fontWeight: 500 }}
                tickFormatter={(value) => `${value}%`}
              />
              <YAxis
                dataKey="sector"
                type="category"
                axisLine={false}
                tickLine={false}
                tick={{ fill: "var(--foreground)", fontSize: 13, fontWeight: 500 }}
                width={250}
              />
              <Tooltip
                cursor={{ fill: "var(--muted)", opacity: 0.2 }}
                contentStyle={{
                  backgroundColor: "var(--popover)",
                  border: "1px solid var(--border)",
                  borderRadius: "12px",
                  boxShadow: "0 10px 25px -5px rgba(0, 0, 0, 0.5), 0 8px 10px -6px rgba(0, 0, 0, 0.5)",
                  padding: "12px",
                }}
                itemStyle={{ color: "var(--popover-foreground)", fontWeight: 700 }}
                formatter={(value: number) => [
                  <span key="val" className={value >= 0 ? "text-emerald-500 font-bold" : "text-rose-500 font-bold"}>
                    {value >= 0 ? "+" : ""}{value}%
                  </span>,
                  <span key="lbl" className="text-muted-foreground font-medium ml-2">YTD Return</span>
                ]}
              />
              <Bar 
                dataKey="ytdReturn" 
                radius={[0, 12, 12, 0]} 
                barSize={24}
                animationDuration={1500}
              >
                {sectors.map((entry, index) => (
                  <Cell
                    key={`cell-${index}`}
                    fill={entry.ytdReturn >= 0 ? "url(#colorPos)" : "url(#colorNeg)"}
                  />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Sector Cards or Dropdown */}
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-lg font-semibold flex items-center gap-2">
          <Library className="h-5 w-5 text-primary" />
          Sector Overview
        </h3>
        {selectedSector && (
          <button 
            onClick={() => setSelectedSector(null)}
            className="text-sm text-muted-foreground hover:text-primary transition-colors"
          >
            Clear Selection
          </button>
        )}
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {sectors.map((sector, index) => (
          <button
            key={sector.sector}
            onClick={() => {
              setSelectedSector(sector.slug);
              setTimeout(() => {
                detailRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
              }, 100);
            }}
            className={cn(
              "text-left glass-card rounded-xl p-5 transition-all duration-300 hover:border-primary/50 hover:shadow-md group",
              selectedSector === sector.slug ? "ring-2 ring-primary border-primary/50 shadow-lg" : "hover:scale-[1.02]",
              `animate-fade-in-delay-${Math.min(index, 4)}`
            )}
          >
            <div className="flex items-start justify-between">
              <div className={cn(
                "flex h-12 w-12 items-center justify-center rounded-xl transition-colors",
                selectedSector === sector.slug ? "bg-primary text-primary-foreground" : "bg-primary/10 text-primary"
              )}>
                <Building2 className="h-6 w-6" />
              </div>
              <Badge
                variant="outline"
                className={cn(
                  "text-xs",
                  sector.ytdReturn >= 0
                    ? "border-emerald-500/30 text-emerald-500"
                    : "border-rose-500/30 text-rose-500"
                )}
              >
                {sector.ytdReturn >= 0 ? (
                  <TrendingUp className="h-3 w-3 mr-1" />
                ) : (
                  <TrendingDown className="h-3 w-3 mr-1" />
                )}
                {sector.ytdReturn >= 0 ? "+" : ""}{sector.ytdReturn}%
              </Badge>
            </div>
            
            <h3 className="mt-4 text-lg font-semibold">{sector.sector}</h3>
            
            <div className="mt-3 flex items-center justify-between text-sm">
              <div>
                <p className="text-muted-foreground">Stocks</p>
                <p className="font-semibold">{sector.company_count}</p>
              </div>
              <div className="text-right">
                <p className="text-muted-foreground">Avg P/E</p>
                <p className="font-semibold font-mono">{sector.avgPE}x</p>
              </div>
            </div>
            
            <div className="mt-4 flex items-center justify-between text-xs text-muted-foreground">
              <span>{selectedSector === sector.slug ? "Currently viewing" : "View sector analysis"}</span>
              <ArrowRight className={cn(
                "h-4 w-4 transition-transform",
                selectedSector === sector.slug ? "text-primary" : "group-hover:translate-x-1"
              )} />
            </div>
          </button>
        ))}
      </div>

      {/* Dynamic Detail View inline rendering */}
      <div ref={detailRef}>
        {selectedSector && (
          <SectorDetailView sectorSlug={selectedSector} />
        )}
      </div>
    </div>
  );
}
