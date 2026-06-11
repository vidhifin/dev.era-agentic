"use client";

import { useEffect, useRef, useState } from "react";
import { AgentChatBox } from "@/components/agent-chat-box";
import { Sparkles, Loader2, AlertTriangle, CalendarClock } from "lucide-react";
import { Markdown } from "@/components/markdown";

const API = process.env.NEXT_PUBLIC_API_URL || "";

// Lightweight markdown-ish renderer (bold headers + bullets), matching agent-chat-box style.
function renderNote(text: string) {
  return text.split("\n").map((line, i) => {
    const t = line.trim();
    if (!t) return <br key={i} />;
    if (/^#{1,4}\s/.test(t)) {
      const lvl = (t.match(/^#+/)?.[0].length ?? 1);
      const txt = t.replace(/^#{1,4}\s*/, "").replace(/\*\*/g, "");
      return <h4 key={i} className={lvl <= 1 ? "font-bold text-base mt-1 mb-2" : "font-semibold text-sm mt-4 mb-1.5"}>{txt}</h4>;
    }
    if (t.startsWith("**") && t.endsWith("**")) return <h4 key={i} className="font-semibold text-sm mt-4 mb-1.5">{t.replace(/\*\*/g, "")}</h4>;
    const bolded = t.replace(/\*\*(.+?)\*\*/g, "‹$1›");
    const parts = bolded.split(/‹|›/);
    const content = parts.map((p, j) => (j % 2 === 1 ? <strong key={j}>{p}</strong> : <span key={j}>{p}</span>));
    if (/^[-*•]\s/.test(t)) return <li key={i} className="ml-4 list-disc text-sm text-muted-foreground">{content}</li>;
    return <p key={i} className="text-sm text-muted-foreground leading-relaxed">{content}</p>;
  });
}

export function EraIntelligence({ ticker = "" }: { ticker?: string }) {
  const [loading, setLoading] = useState(false);
  const [note, setNote] = useState<string>("");
  const [genDate, setGenDate] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const lastTicker = useRef<string>("");

  async function load() {
    setLoading(true); setError(null); setNote(""); setGenDate("");
    try {
      // Day-bound, user-agnostic note — generated once per stock per day on the
      // server and shared across all users (server caches it).
      const res = await fetch(`${API}/api/era/intelligence/${encodeURIComponent(ticker)}`);
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || "Failed to load note");
      setNote(data.note || "");
      setGenDate(data.generated_date || "");
    } catch {
      setError("Couldn't load the equity note just now. Please try again shortly.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (ticker && lastTicker.current !== ticker) {
      lastTicker.current = ticker;
      load();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ticker]);

  return (
    <div className="space-y-6">
      {/* Day-cached equity note */}
      <div className="glass-card rounded-xl p-6">
        <div className="flex items-center justify-between mb-4 gap-3 flex-wrap">
          <h3 className="text-lg font-semibold flex items-center gap-2">
            <Sparkles className="h-5 w-5 text-accent" /> Intrynsic Intelligence — equity note
          </h3>
          {genDate && !loading && (
            <span className="text-xs text-muted-foreground flex items-center gap-1.5">
              <CalendarClock className="h-3.5 w-3.5" /> Generated {genDate} · refreshes daily
            </span>
          )}
        </div>
        {loading ? (
          <div className="flex items-center gap-2 text-muted-foreground py-10 justify-center">
            <Loader2 className="h-5 w-5 animate-spin" /> Synthesizing price, earnings, valuation, ownership & news…
          </div>
        ) : error ? (
          <div className="flex flex-col items-start gap-2 text-sm">
            <div className="flex items-center gap-2 text-destructive"><AlertTriangle className="h-4 w-4" />{error}</div>
            <button onClick={load} className="rounded-lg border border-border/60 px-3 py-1.5 text-xs font-medium hover:bg-secondary/40 transition-colors">
              Retry
            </button>
          </div>
        ) : note ? (
          <div className="max-w-none"><Markdown>{note}</Markdown></div>
        ) : (
          <p className="text-sm text-muted-foreground">No note yet.</p>
        )}
      </div>

      {/* Follow-up chat (per-user RAG assistant) */}
      <AgentChatBox ticker={ticker} />
    </div>
  );
}
