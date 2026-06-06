"use client";

import { useEffect, useRef, useState } from "react";
import { AgentChatBox } from "@/components/agent-chat-box";
import { Sparkles, Loader2, AlertTriangle, FileText } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_URL || "";

const NOTE_PROMPT =
  "Generate a concise, structured equity intelligence note. Use short markdown " +
  "sections with bold headers in this order: **Business**, **Price & Earnings " +
  "Trajectory**, **Valuation**, **Shareholding & Ownership**, **Recent News & " +
  "Catalysts**, **Key Risks**. Be specific with numbers where available, ground " +
  "every claim in the retrieved documents/data, and keep it under 400 words.";

function anonId(): string {
  if (typeof window === "undefined") return "dash-note";
  let id = localStorage.getItem("era_anon_id");
  if (!id) {
    id = (typeof crypto !== "undefined" && crypto.randomUUID) ? crypto.randomUUID() : `anon-${Math.random().toString(36).slice(2)}`;
    localStorage.setItem("era_anon_id", id);
  }
  return id;
}

// Lightweight markdown-ish renderer (bold headers + bullets), matching agent-chat-box style.
function renderNote(text: string) {
  return text.split("\n").map((line, i) => {
    const t = line.trim();
    if (!t) return <br key={i} />;
    if (t.startsWith("**") && t.endsWith("**")) return <h4 key={i} className="font-semibold text-sm mt-4 mb-1.5">{t.replace(/\*\*/g, "")}</h4>;
    const bolded = t.replace(/\*\*(.+?)\*\*/g, "‹$1›"); // mark inline bold
    const parts = bolded.split(/‹|›/);
    const content = parts.map((p, j) => (j % 2 === 1 ? <strong key={j}>{p}</strong> : <span key={j}>{p}</span>));
    if (/^[-*•]\s/.test(t)) return <li key={i} className="ml-4 list-disc text-sm text-muted-foreground">{content}</li>;
    return <p key={i} className="text-sm text-muted-foreground leading-relaxed">{content}</p>;
  });
}

export function EraIntelligence({ ticker = "" }: { ticker?: string }) {
  const [loading, setLoading] = useState(false);
  const [note, setNote] = useState<string>("");
  const [sources, setSources] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const lastTicker = useRef<string>("");

  async function generate() {
    setLoading(true); setError(null); setNote(""); setSources([]);
    try {
      const res = await fetch(`${API}/api/era/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ticker, message: NOTE_PROMPT, history: [], anon_id: anonId(), session_id: "", new_chat: true,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || data.detail || "Failed to generate note");
      setNote(data.response || "");
      setSources(data.doc_sources || []);
    } catch (e: any) {
      setError("Couldn't generate the equity note just now. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  // Auto-generate once per ticker when the tab mounts.
  useEffect(() => {
    if (ticker && lastTicker.current !== ticker) {
      lastTicker.current = ticker;
      generate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ticker]);

  return (
    <div className="space-y-6">
      {/* Auto equity note */}
      <div className="glass-card rounded-xl p-6">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold flex items-center gap-2">
            <Sparkles className="h-5 w-5 text-accent" /> ERA Intelligence — equity note
          </h3>
          {!loading && (
            <button onClick={generate} className="text-xs font-semibold text-accent hover:underline">Regenerate</button>
          )}
        </div>
        {loading ? (
          <div className="flex items-center gap-2 text-muted-foreground py-10 justify-center">
            <Loader2 className="h-5 w-5 animate-spin" /> Synthesizing price, earnings, valuation, ownership & news…
          </div>
        ) : error ? (
          <div className="flex items-center gap-3 text-destructive text-sm"><AlertTriangle className="h-4 w-4" />{error}</div>
        ) : note ? (
          <>
            <div className="prose-sm max-w-none">{renderNote(note)}</div>
            {sources.length > 0 && (
              <div className="mt-4 pt-4 border-t border-border/40">
                <h4 className="text-xs uppercase font-semibold text-muted-foreground mb-2 flex items-center gap-1.5"><FileText className="h-3.5 w-3.5" /> Sources</h4>
                <div className="flex flex-wrap gap-1.5">
                  {sources.map((s, i) => <span key={i} className="text-[11px] bg-secondary/50 border border-border/40 rounded px-1.5 py-0.5">{s}</span>)}
                </div>
              </div>
            )}
          </>
        ) : (
          <p className="text-sm text-muted-foreground">No note yet.</p>
        )}
      </div>

      {/* Follow-up chat (existing RAG assistant) */}
      <AgentChatBox ticker={ticker} />
    </div>
  );
}
