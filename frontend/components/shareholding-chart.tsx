"use client";

import { useMemo } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Users } from "lucide-react";

// In-bar % label — only drawn when the segment is tall/wide enough to fit it.
// White fill with a dark stroke behind it stays readable on every segment colour.
function renderBarLabel(props: any) {
  const { x, y, width, height, value } = props;
  if (value == null || height < 16 || width < 24) return null;
  return (
    <text
      x={x + width / 2}
      y={y + height / 2}
      textAnchor="middle"
      dominantBaseline="central"
      fontSize={11}
      fontWeight={600}
      fill="#ffffff"
      stroke="rgba(0,0,0,0.35)"
      strokeWidth={0.6}
      paintOrder="stroke"
    >
      {Number(value).toFixed(1)}%
    </text>
  );
}

// Readable tooltip with an opaque card background (Tailwind tokens resolve here
// regardless of the underlying colour format).
function ShTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-border bg-popover px-3 py-2 text-xs shadow-md">
      <div className="mb-1 font-semibold text-foreground">{label}</div>
      {payload.map((p: any) => (
        <div key={p.dataKey} className="flex items-center justify-between gap-4">
          <span className="flex items-center gap-1.5 text-muted-foreground">
            <span className="inline-block h-2 w-2 rounded-sm" style={{ background: p.color }} />
            {p.name}
          </span>
          <span className="font-mono font-medium text-foreground">{Number(p.value).toFixed(2)}%</span>
        </div>
      ))}
    </div>
  );
}

interface ShareholdingRow {
  quarter_end: string;
  promoter_pct: number | null;
  fii_pct: number | null;
  dii_pct: number | null;
  public_pct: number | null;
}

// Map raw quarter-end date (e.g. "2025-03-31") to a compact label "Mar '25".
function qLabel(d: string): string {
  if (!d) return "";
  const [y, m] = d.split("-");
  const month = { "03": "Mar", "06": "Jun", "09": "Sep", "12": "Dec" }[m] || m;
  return `${month} '${(y || "").slice(-2)}`;
}

const SERIES = [
  { key: "promoter_pct", name: "Promoters", color: "#6366f1" },
  { key: "fii_pct", name: "FII", color: "#10b981" },
  { key: "dii_pct", name: "DII", color: "#f59e0b" },
  { key: "public_pct", name: "Public", color: "#94a3b8" },
] as const;

export function ShareholdingChart({ data }: { data: ShareholdingRow[] }) {
  const chartData = useMemo(
    () =>
      (data || []).map((r) => ({
        quarter: qLabel(r.quarter_end),
        promoter_pct: r.promoter_pct ?? 0,
        fii_pct: r.fii_pct ?? 0,
        dii_pct: r.dii_pct ?? 0,
        public_pct: r.public_pct ?? 0,
      })),
    [data]
  );

  if (!chartData.length) return null;

  const latest = data[data.length - 1];
  const prev = data.length > 1 ? data[data.length - 2] : null;
  const promoterDelta =
    prev && latest.promoter_pct != null && prev.promoter_pct != null
      ? latest.promoter_pct - prev.promoter_pct
      : null;

  return (
    <div className="glass-card rounded-2xl p-5 shadow-soft">
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-base font-semibold flex items-center gap-2">
          <Users className="h-4 w-4 text-primary" /> Shareholding Pattern
        </h3>
        {promoterDelta != null && Math.abs(promoterDelta) >= 0.01 && (
          <span
            className={
              "text-xs font-medium " +
              (promoterDelta >= 0 ? "text-green-500" : "text-destructive")
            }
          >
            Promoter {promoterDelta >= 0 ? "+" : ""}
            {promoterDelta.toFixed(2)}% QoQ
          </span>
        )}
      </div>
      <ResponsiveContainer width="100%" height={260}>
        <BarChart data={chartData} margin={{ top: 4, right: 8, left: -8, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" opacity={0.3} />
          <XAxis dataKey="quarter" tick={{ fontSize: 11 }} stroke="hsl(var(--muted-foreground))" />
          <YAxis
            tick={{ fontSize: 11 }}
            stroke="hsl(var(--muted-foreground))"
            domain={[0, 100]}
            ticks={[0, 25, 50, 75, 100]}
            allowDataOverflow
            tickFormatter={(v) => `${v}%`}
          />
          <Tooltip cursor={{ fill: "hsl(0 0% 50% / 0.08)" }} content={<ShTooltip />} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          {SERIES.map((s) => (
            <Bar key={s.key} dataKey={s.key} name={s.name} stackId="sh" fill={s.color}>
              <LabelList dataKey={s.key} content={renderBarLabel} />
            </Bar>
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
