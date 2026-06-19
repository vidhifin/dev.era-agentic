"use client";

/**
 * Global floating AI-research chat.
 *
 * A bottom-right FAB that opens a slide-over drawer wrapping the existing
 * AgentChatBox. Available on every inner-app page via the shell. Sits at
 * bottom-right; the voice mic lives at bottom-left so the two never overlap.
 */

import { useState, useEffect, useCallback } from "react";
import { cn } from "@/lib/utils";
import { Bot, X, Sparkles } from "lucide-react";
import { AgentChatBox } from "@/components/agent-chat-box";

// Mirror of the key used in AgentChatBox so we can read the active session.
const activeChatKey = (t: string) => `era_chat_active_${t || "GLOBAL"}`;
const anonId = () => {
  try { return localStorage.getItem("era_anon_id") || ""; } catch { return ""; }
};

function endChatSession(ticker: string) {
  try {
    const raw = localStorage.getItem(activeChatKey(ticker));
    if (!raw) return;
    const s = JSON.parse(raw);
    if (!s.sessionId) return;
    const body = JSON.stringify({ session_id: s.sessionId, ticker, anon_id: anonId() });
    const sent = navigator.sendBeacon(
      "/api/era/chat/end_session",
      new Blob([body], { type: "application/json" }),
    );
    if (!sent) {
      fetch("/api/era/chat/end_session", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body, keepalive: true, credentials: "include",
      }).catch(() => {});
    }
  } catch { /* non-fatal */ }
}

export function FloatingChat() {
  const [open, setOpen] = useState(false);
  const [ticker, setTicker] = useState("");
  // The company the open conversation is actually about — may differ from the
  // page URL ticker when a past chat for another stock is loaded.
  const [activeTicker, setActiveTicker] = useState("");

  // Pick up the ticker currently in the URL so the chat is context-aware.
  const syncTicker = useCallback(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    setTicker((sp.get("ticker") || "").toUpperCase());
  }, []);

  useEffect(() => { syncTicker(); }, [syncTicker]);

  // Close on Escape.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { endChatSession(ticker); setOpen(false); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, ticker]);

  const closeChat = () => { endChatSession(ticker); setOpen(false); };
  const toggle = () => { if (open) { closeChat(); } else { syncTicker(); setOpen(true); } };

  return (
    <>
      {/* FAB */}
      <button
        onClick={toggle}
        aria-label={open ? "Close AI research chat" : "Open AI research chat"}
        className={cn(
          "fixed bottom-6 right-6 z-50 flex h-14 w-14 items-center justify-center rounded-full",
          "bg-accent text-accent-foreground shadow-float glow-ai transition-transform hover:scale-105 active:scale-95",
        )}
      >
        {open ? <X className="h-6 w-6" /> : <Bot className="h-6 w-6" />}
      </button>

      {/* Dimmed + blurred backdrop */}
      <div
        onClick={closeChat}
        aria-hidden="true"
        className={cn(
          "fixed inset-0 z-40 bg-background/70 backdrop-blur-md transition-opacity duration-300",
          open ? "opacity-100 pointer-events-auto" : "opacity-0 pointer-events-none",
        )}
      />

      {/* Near-fullscreen panel */}
      <aside
        aria-hidden={!open}
        aria-label="AI research chat"
        className={cn(
          "fixed inset-3 sm:inset-6 lg:inset-10 z-50 flex flex-col overflow-hidden rounded-2xl border border-border/50 bg-background shadow-float transition-all duration-300 ease-out",
          open ? "opacity-100 scale-100 pointer-events-auto" : "opacity-0 scale-[0.98] pointer-events-none",
        )}
      >
        <div className="flex items-center gap-2 border-b border-border/50 px-4 py-3 shrink-0">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent/20 text-accent">
            <Sparkles className="h-4 w-4" />
          </div>
          <p className="font-semibold text-sm">AI Research {activeTicker && <span className="text-muted-foreground font-normal">· {activeTicker}</span>}</p>
          <button
            onClick={closeChat}
            className="ml-auto flex h-8 w-8 items-center justify-center rounded-lg hover:bg-muted/50 transition-colors"
            aria-label="Close"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="flex-1 min-h-0 p-3 sm:p-4">
          {/* Only mount the chat when open so it doesn't run while hidden. `fill` makes it span the panel. */}
          {open && <AgentChatBox ticker={ticker} fill withHistory onTickerChange={setActiveTicker} />}
        </div>
      </aside>
    </>
  );
}
