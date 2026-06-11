"use client";

import { useEffect, useState } from "react";

// Generic, positive retail-investor testimonials (illustrative — no named firms).
const ITEMS = [
  { q: "Finally, institutional-grade research I can actually understand. Intrynsic changed how I pick stocks.", a: "Retail investor, Mumbai" },
  { q: "The intrinsic-value breakdowns are gold — I stopped guessing and started reasoning.", a: "Long-term investor, Bengaluru" },
  { q: "Screening, valuation, and the 'why' behind every number, all in one place.", a: "DIY investor, Pune" },
  { q: "I do my own fundamental research in minutes now, not whole weekends.", a: "Self-directed investor, Delhi" },
  { q: "It's like having a sharp equity analyst on call. Worth every minute.", a: "Retail investor, Hyderabad" },
];

export function TestimonialReel() {
  const [i, setI] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setI((v) => (v + 1) % ITEMS.length), 4500);
    return () => clearInterval(t);
  }, []);
  const it = ITEMS[i];
  return (
    <div style={{ borderLeft: "2px solid oklch(0.80 0.155 82 / 0.25)", paddingLeft: "20px", minHeight: "86px" }}>
      <style>{`@keyframes eraReelFade{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}`}</style>
      <p key={i} style={{ fontFamily: "'Playfair Display', serif", fontSize: "14px", fontStyle: "italic", color: "var(--muted-foreground)", lineHeight: 1.7, margin: "0 0 8px", animation: "eraReelFade 0.6s ease" }}>
        &ldquo;{it.q}&rdquo;
      </p>
      <div style={{ fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.1em" }}>&mdash; {it.a}</div>
      <div style={{ display: "flex", gap: "5px", marginTop: "12px" }}>
        {ITEMS.map((_, idx) => (
          <span key={idx} style={{ width: idx === i ? "16px" : "6px", height: "3px", borderRadius: "2px", background: idx === i ? "oklch(0.80 0.155 82)" : "var(--border)", transition: "all 0.4s ease" }} />
        ))}
      </div>
    </div>
  );
}
