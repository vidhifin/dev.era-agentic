"use client";

import { useEffect, useState } from "react";
import { Activity } from "lucide-react";
import { api, ApiError } from "@/lib/api";

// Macro metrics to surface in the ticker, in display order.
// Keys are macro_data metric identifiers; labels are human-friendly.
const MACRO_METRICS: { key: string; label: string }[] = [
  { key: "nifty50", label: "Nifty 50" },
  { key: "bse_sensex", label: "Sensex" },
  { key: "india_repo_rate_pct", label: "Repo Rate" },
  { key: "usd_inr", label: "USD/INR" },
  { key: "india_cpi_yoy", label: "CPI Inflation" },
  { key: "india_gdp_growth_pct", label: "GDP Growth" },
];

// Shape returned by GET /api/macro
interface MacroResponse {
  metrics: Record<string, { date: string; value: number }[]>;
  units: Record<string, string>;
  missing?: string[];
}

interface MacroChip {
  name: string;
  value: string;
}

function formatValue(value: number, unit?: string): string {
  const u = (unit || "").toLowerCase();
  if (u === "pct" || u === "percent" || u === "%") {
    return `${value.toFixed(2)}%`;
  }
  // Large index levels — group with thousands separators, no decimals.
  if (Math.abs(value) >= 1000) {
    return value.toLocaleString("en-IN", { maximumFractionDigits: 2 });
  }
  return value.toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

export function MacroTicker() {
  const [indicators, setIndicators] = useState<MacroChip[] | null>(null);
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    let active = true;
    const params = MACRO_METRICS.map((m) => m.key).join(",");

    api
      .get<MacroResponse>(`/api/macro?metrics=${encodeURIComponent(params)}`)
      .then((res) => {
        if (!active) return;
        const chips: MacroChip[] = [];
        for (const { key, label } of MACRO_METRICS) {
          const series = res.metrics?.[key];
          if (!series || series.length === 0) continue;
          const latest = series[series.length - 1];
          chips.push({ name: label, value: formatValue(latest.value, res.units?.[key]) });
        }
        if (chips.length === 0) {
          // Nothing usable — hide the (non-critical) chrome.
          setHidden(true);
          return;
        }
        setIndicators(chips);
      })
      .catch((err) => {
        if (!active) return;
        // Non-critical chrome: on any API error, hide the bar.
        if (err instanceof ApiError || err instanceof Error) {
          setHidden(true);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  if (hidden) return null;

  // Loading state: static skeleton chips that match the marquee visual.
  const data: MacroChip[] =
    indicators ??
    MACRO_METRICS.map((m) => ({ name: m.label, value: "—" }));

  return (
    <div className="glass border-b border-border/50 overflow-hidden">
      <div className="flex animate-marquee gap-8 px-4 py-2 whitespace-nowrap">
        {[...data, ...data].map((indicator, index) => (
          <div
            key={`${indicator.name}-${index}`}
            className="flex items-center gap-3 text-sm"
          >
            <Activity className="h-3.5 w-3.5 text-muted-foreground" />
            <span className="text-muted-foreground">{indicator.name}</span>
            <span className="font-semibold font-mono">{indicator.value}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// Add marquee animation to globals.css if not present
