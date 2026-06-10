"use client";

import { useEffect, useState, type CSSProperties } from "react";

const GOLD = "#f0b429";

const DEFAULT_STATES = [
  "SEARCHING FOR SUBJECT",
  "ANALYSING FUNDAMENTALS",
  "MODELLING CASH FLOWS",
  "COMPILING INTELLIGENCE",
];

/**
 * POI-style "intercept scan" loader. Purely cosmetic — it sits on top of a
 * pending fetch and is unmounted the moment data arrives. The progress bar is a
 * fake ramp capped at 94% so it never claims completion before the real result.
 */
export function ScanLoader({
  codename = "SUBJECT",
  states = DEFAULT_STATES,
  className = "",
}: {
  codename?: string;
  states?: string[];
  className?: string;
}) {
  const [pct, setPct] = useState(6);
  const [dots, setDots] = useState(0);

  useEffect(() => {
    const p = setInterval(
      () => setPct((v) => (v >= 94 ? 94 : v + Math.random() * 6 + 2)),
      240,
    );
    const d = setInterval(() => setDots((v) => (v + 1) % 4), 300);
    return () => {
      clearInterval(p);
      clearInterval(d);
    };
  }, []);

  const si = Math.min(states.length - 1, Math.floor((pct / 100) * states.length));
  const tick = (pos: CSSProperties): CSSProperties => ({
    position: "absolute",
    width: 10,
    height: 10,
    border: `1px solid ${GOLD}`,
    opacity: 0.8,
    ...pos,
  });

  return (
    <div
      className={className}
      role="status"
      aria-label={`${states[si]} — ${codename}`}
      style={{
        fontFamily: '"SF Mono", ui-monospace, Menlo, Consolas, monospace',
        border: `1px solid ${GOLD}55`,
        position: "relative",
        width: "100%",
        maxWidth: 460,
      }}
    >
      <span style={tick({ top: -1, left: -1, borderRight: 0, borderBottom: 0 })} />
      <span style={tick({ top: -1, right: -1, borderLeft: 0, borderBottom: 0 })} />
      <span style={tick({ bottom: -1, left: -1, borderRight: 0, borderTop: 0 })} />
      <span style={tick({ bottom: -1, right: -1, borderLeft: 0, borderTop: 0 })} />

      <div
        style={{
          position: "relative",
          height: 36,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "0 14px",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            position: "absolute",
            inset: 0,
            width: `${pct}%`,
            background: GOLD,
            transition: "width .25s linear",
          }}
        />
        <span
          style={{
            position: "relative",
            zIndex: 2,
            color: "#fff",
            mixBlendMode: "difference",
            fontWeight: 700,
            letterSpacing: "0.12em",
            fontSize: 13,
            whiteSpace: "nowrap",
          }}
        >
          {states[si]}
          <span className="animate-pulse" style={{ marginLeft: 3 }}>_</span>
        </span>
        <span style={{ position: "relative", zIndex: 2, display: "flex", gap: 5, flexShrink: 0 }}>
          {[0, 1, 2].map((i) => (
            <i
              key={i}
              style={{ width: 6, height: 6, background: "#0a0a0a", opacity: i < dots ? 1 : 0.25 }}
            />
          ))}
        </span>
      </div>

      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 14,
          height: 32,
          padding: "0 14px",
          background: "#07080a",
          borderTop: `1px solid ${GOLD}55`,
        }}
      >
        <span style={{ fontSize: 11, letterSpacing: "0.16em", color: "var(--muted-foreground)" }}>
          CODENAME:
        </span>
        <span style={{ fontSize: 12, letterSpacing: "0.14em", color: GOLD, fontWeight: 700 }}>
          {codename || "SUBJECT"}
        </span>
        <span style={{ marginLeft: "auto", fontSize: 11, color: "var(--muted-foreground)" }}>
          {Math.round(pct)}%
        </span>
      </div>
    </div>
  );
}
