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
  LabelList,
} from "recharts";
import { TrendingUp, TrendingDown, Building2, ArrowRight, Library, Activity, Sparkles } from "lucide-react";
import { useEffect, useState, useRef } from "react";
import { SectorDetailView } from "@/components/sector-detail-view";
import { motion, AnimatePresence, useMotionTemplate, useMotionValue } from "framer-motion";

interface SectorData {
  sector: string;
  slug: string;
  company_count: number;
  avgPE: number;
  ytdReturn: number;
}

// ─── Animation Variants ──────────────────────────────────────────────────
const fadeUp = {
  hidden: { opacity: 0, y: 20 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.6, ease: [0.16, 1, 0.3, 1] } },
};

const staggerContainer = {
  hidden: { opacity: 0 },
  visible: {
    opacity: 1,
    transition: { staggerChildren: 0.08, delayChildren: 0.1 },
  },
};

// ─── Spotlight Card Component ────────────────────────────────────────────
function SpotlightCard({
  children,
  className,
  isSelected,
  onClick,
}: {
  children: React.ReactNode;
  className?: string;
  isSelected?: boolean;
  onClick?: () => void;
}) {
  const mouseX = useMotionValue(0);
  const mouseY = useMotionValue(0);

  function handleMouseMove({ currentTarget, clientX, clientY }: React.MouseEvent) {
    const { left, top } = currentTarget.getBoundingClientRect();
    mouseX.set(clientX - left);
    mouseY.set(clientY - top);
  }

  return (
    <motion.button
      variants={fadeUp}
      onClick={onClick}
      onMouseMove={handleMouseMove}
      className={cn(
        "group relative w-full text-left overflow-hidden rounded-2xl border bg-card/40 p-6 backdrop-blur-xl transition-all duration-500",
        isSelected 
          ? "border-primary/50 shadow-[0_8px_30px_-12px_rgba(var(--primary),0.3)] scale-[1.02]" 
          : "border-border hover:border-primary/30 hover:shadow-soft hover:scale-[1.01]",
        className
      )}
    >
      <motion.div
        className="pointer-events-none absolute -inset-px rounded-2xl opacity-0 transition-opacity duration-300 group-hover:opacity-100"
        style={{
          background: useMotionTemplate`
            radial-gradient(
              350px circle at ${mouseX}px ${mouseY}px,
              var(--ring),
              transparent 80%
            )
          `,
        }}
      />
      {/* Subtle background glow for selected state */}
      {isSelected && (
        <div className="absolute inset-0 bg-primary/5 pointer-events-none" />
      )}
      <div className="relative z-10">{children}</div>
    </motion.button>
  );
}

// ─── Custom Tooltip ──────────────────────────────────────────────────────
const CustomTooltip = ({ active, payload, label }: any) => {
  if (active && payload && payload.length) {
    const val = payload[0].value;
    const isPositive = val >= 0;
    return (
      <div className="rounded-xl border border-border bg-card/80 p-4 shadow-float backdrop-blur-xl">
        <p className="mb-2 text-sm font-bold text-muted-foreground uppercase tracking-wider">{label}</p>
        <div className="flex items-center gap-2">
          <span className={cn("text-2xl font-black font-mono", isPositive ? "text-emerald-500" : "text-rose-500")}>
            {isPositive ? "+" : ""}{val}%
          </span>
          <span className="text-xs font-semibold text-muted-foreground uppercase">YTD</span>
        </div>
      </div>
    );
  }
  return null;
};

// ─── Main View Component ─────────────────────────────────────────────────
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
      <div className="flex h-[70vh] items-center justify-center">
        <div className="flex flex-col items-center gap-4">
          <div className="relative flex h-12 w-12 items-center justify-center">
            <div className="absolute inset-0 rounded-full border-t-2 border-primary animate-spin" />
            <Activity className="h-5 w-5 text-primary animate-pulse" />
          </div>
          <p className="text-sm font-mono tracking-widest text-muted-foreground uppercase animate-pulse">Initializing Hub</p>
        </div>
      </div>
    );
  }

  return (
    <motion.div initial="hidden" animate="visible" variants={staggerContainer} className="space-y-8 pb-12">
      
      {/* ── Hero Header ── */}
      <motion.div variants={fadeUp} className="relative overflow-hidden rounded-3xl border border-border bg-card/40 p-8 shadow-soft backdrop-blur-xl sm:p-10">
        {/* Ambient background glow */}
        <div className="pointer-events-none absolute right-0 top-0 h-[500px] w-[500px] -translate-y-1/2 translate-x-1/3 opacity-[0.15]" 
             style={{ background: "radial-gradient(circle, var(--primary) 0%, transparent 70%)", filter: "blur(60px)" }} />
        
        <div className="relative z-10 flex flex-col md:flex-row md:items-end justify-between gap-6">
          <div>
            <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-primary/20 bg-primary/10 px-3 py-1 text-xs font-semibold text-primary">
              <Sparkles className="h-3.5 w-3.5" /> Institutional Grade
            </div>
            <h1 className="font-[family-name:var(--font-playfair)] text-4xl sm:text-5xl font-bold tracking-tight text-foreground mb-4">
              Sector Intelligence
            </h1>
            <p className="max-w-xl text-base text-muted-foreground">
              Deep-dive into sector performance, average valuations, and AI-driven market rotations across the entire Indian equity market.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <div className="flex h-3 w-3 items-center justify-center">
              <span className="absolute h-3 w-3 rounded-full bg-emerald-500 opacity-75 animate-ping" />
              <span className="relative h-2 w-2 rounded-full bg-emerald-500" />
            </div>
            <span className="text-xs font-mono font-bold uppercase tracking-wider text-muted-foreground">Live Market Data</span>
          </div>
        </div>
      </motion.div>

      {/* ── Performance Chart ── */}
      <motion.div variants={fadeUp} className="rounded-3xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-xl sm:p-8">
        <div className="mb-8 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10 text-primary">
              <TrendingUp className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-xl font-bold">YTD Performance Heatmap</h3>
              <p className="text-xs text-muted-foreground mt-0.5">Ranked by Year-to-Date Returns</p>
            </div>
          </div>
        </div>
        
        <div className="h-[600px] w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={sectors.slice(0, 15)} layout="vertical" margin={{ left: 10, right: 30, top: 0, bottom: 0 }}>
              <defs>
                <linearGradient id="chartGlowPos" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor="#10b981" stopOpacity={0.6} />
                  <stop offset="100%" stopColor="#34d399" stopOpacity={1} />
                </linearGradient>
                <linearGradient id="chartGlowNeg" x1="1" y1="0" x2="0" y2="0">
                  <stop offset="0%" stopColor="#f43f5e" stopOpacity={0.6} />
                  <stop offset="100%" stopColor="#fb7185" stopOpacity={1} />
                </linearGradient>
              </defs>
              <CartesianGrid horizontal={false} stroke="var(--border)" strokeDasharray="4 4" opacity={0.5} />
              <XAxis
                type="number"
                axisLine={false}
                tickLine={false}
                tick={{ fill: "var(--muted-foreground)", fontSize: 11, fontFamily: "var(--font-mono)", fontWeight: 600 }}
                tickFormatter={(value) => `${value}%`}
              />
              <YAxis
                dataKey="sector"
                type="category"
                axisLine={false}
                tickLine={false}
                tick={{ fill: "var(--foreground)", fontSize: 12, fontWeight: 600 }}
                width={200}
              />
              <Tooltip cursor={{ fill: "var(--muted)", opacity: 0.15 }} content={<CustomTooltip />} />
              <Bar 
                dataKey="ytdReturn" 
                radius={[0, 8, 8, 0]} 
                barSize={20}
                animationDuration={1500}
                animationEasing="ease-out"
              >
                {sectors.map((entry, index) => (
                  <Cell
                    key={`cell-${index}`}
                    fill={entry.ytdReturn >= 0 ? "url(#chartGlowPos)" : "url(#chartGlowNeg)"}
                    className="drop-shadow-[0_4px_12px_rgba(0,0,0,0.15)] hover:opacity-80 transition-opacity"
                  />
                ))}
                <LabelList
                  dataKey="ytdReturn"
                  position="right"
                  formatter={(v: number) => `${v >= 0 ? "+" : ""}${Number(v).toFixed(1)}%`}
                  style={{ fill: "var(--foreground)", fontSize: 11, fontWeight: 700, fontFamily: "var(--font-mono)" }}
                />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </motion.div>

      {/* ── Sector Tiles Header ── */}
      <motion.div variants={fadeUp} className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 pt-6">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent/10 text-accent">
            <Library className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-xl font-bold">Sector Explorer</h3>
            <p className="text-xs text-muted-foreground mt-0.5">Select a sector to view deep analysis</p>
          </div>
        </div>
        <AnimatePresence>
          {selectedSector && (
            <motion.button 
              initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.9 }}
              onClick={() => setSelectedSector(null)}
              className="rounded-xl border border-border bg-card/50 px-4 py-2 text-xs font-bold text-muted-foreground hover:bg-background hover:text-foreground transition-all shadow-sm"
            >
              Clear Selection ✕
            </motion.button>
          )}
        </AnimatePresence>
      </motion.div>

      {/* ── Sector Tiles Grid ── */}
      <motion.div variants={staggerContainer} className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {sectors.map((sector) => (
          <SpotlightCard
            key={sector.slug}
            isSelected={selectedSector === sector.slug}
            onClick={() => {
              setSelectedSector(sector.slug);
              setTimeout(() => {
                detailRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
              }, 150);
            }}
          >
            <div className="flex items-start justify-between mb-6">
              <div className={cn(
                "flex h-12 w-12 items-center justify-center rounded-xl shadow-sm transition-colors duration-500",
                selectedSector === sector.slug ? "bg-primary text-primary-foreground shadow-primary/25" : "bg-primary/10 text-primary border border-primary/20"
              )}>
                <Building2 className="h-6 w-6" />
              </div>
              <Badge
                variant="outline"
                className={cn(
                  "font-mono text-xs px-2 py-0.5 border shadow-sm",
                  sector.ytdReturn >= 0
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                    : "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-400"
                )}
              >
                {sector.ytdReturn >= 0 ? "+" : ""}{sector.ytdReturn}%
              </Badge>
            </div>
            
            <h3 className="text-lg font-bold text-foreground mb-4 line-clamp-1">{sector.sector}</h3>
            
            <div className="grid grid-cols-2 gap-4">
              <div className="rounded-xl border border-border/50 bg-background/50 p-3">
                <p className="text-[10px] uppercase tracking-wider text-muted-foreground font-bold mb-1">Stocks</p>
                <p className="font-mono text-sm font-semibold">{sector.company_count}</p>
              </div>
              <div className="rounded-xl border border-border/50 bg-background/50 p-3 text-right">
                <p className="text-[10px] uppercase tracking-wider text-muted-foreground font-bold mb-1">Avg P/E</p>
                <p className="font-mono text-sm font-semibold">{sector.avgPE}x</p>
              </div>
            </div>
            
            <div className="mt-5 flex items-center justify-between text-xs font-semibold text-muted-foreground">
              <span>{selectedSector === sector.slug ? "Active view" : "Explore sector"}</span>
              <ArrowRight className={cn(
                "h-4 w-4 transition-transform duration-300",
                selectedSector === sector.slug ? "text-primary translate-x-1" : "group-hover:translate-x-1 group-hover:text-primary"
              )} />
            </div>
          </SpotlightCard>
        ))}
      </motion.div>

      {/* ── Dynamic Detail View ── */}
      <AnimatePresence>
        {selectedSector && (
          <motion.div 
            ref={detailRef}
            initial={{ opacity: 0, y: 40 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.5, type: "spring", bounce: 0.1 }}
            className="pt-8"
          >
            <div className="flex items-center gap-4 mb-6">
              <div className="h-px flex-1 bg-gradient-to-r from-transparent via-border to-transparent" />
              <span className="text-xs font-mono font-bold uppercase tracking-widest text-muted-foreground">Deep Analysis</span>
              <div className="h-px flex-1 bg-gradient-to-r from-transparent via-border to-transparent" />
            </div>
            <SectorDetailView sectorSlug={selectedSector} />
          </motion.div>
        )}
      </AnimatePresence>
      
    </motion.div>
  );
}
