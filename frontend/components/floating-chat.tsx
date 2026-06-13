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

export function FloatingChat() {
  const [open, setOpen] = useState(false);
  const [ticker, setTicker] = useState("");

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
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const toggle = () => { if (!open) syncTicker(); setOpen((o) => !o); };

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

      {/* Backdrop */}
      <div
        onClick={() => setOpen(false)}
        aria-hidden="true"
        className={cn(
          "fixed inset-0 z-40 bg-background/60 backdrop-blur-sm transition-opacity duration-300",
          open ? "opacity-100 pointer-events-auto" : "opacity-0 pointer-events-none",
        )}
      />

      {/* Drawer */}
      <aside
        aria-hidden={!open}
        aria-label="AI research chat"
        className={cn(
          "fixed right-0 top-0 z-50 flex h-screen w-full flex-col border-l border-border/50 bg-background shadow-float transition-transform duration-300 ease-in-out",
          "sm:w-[480px] lg:w-[560px]",
          open ? "translate-x-0" : "translate-x-full",
        )}
      >
        <div className="flex items-center gap-2 border-b border-border/50 px-4 py-3 shrink-0">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent/20 text-accent">
            <Sparkles className="h-4 w-4" />
          </div>
          <p className="font-semibold text-sm">AI Research {ticker && <span className="text-muted-foreground font-normal">· {ticker}</span>}</p>
          <button
            onClick={() => setOpen(false)}
            className="ml-auto flex h-8 w-8 items-center justify-center rounded-lg hover:bg-muted/50 transition-colors"
            aria-label="Close"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-3">
          {/* Only mount the chat when open so it doesn't run while hidden. */}
          {open && <AgentChatBox ticker={ticker} />}
        </div>
      </aside>
    </>
  );
}
