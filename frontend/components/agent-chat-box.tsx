"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Markdown } from "@/components/markdown";
import {
  Bot, User, Send, Sparkles, Plus, MessageSquare, ChevronRight, FileText,
} from "lucide-react";
import { api } from "@/lib/api";
import { consumeGuestQuota } from "@/lib/guest";

interface Citation {
  n: number;
  label: string;
  snippet?: string;
  url?: string | null;
}

interface Message {
  role: "user" | "assistant";
  message: string;
  error?: boolean;
  citations?: Citation[];
}

interface ChatResponse {
  response: string;
  messages: string[];
  session_id: string | null;
  doc_sources: string[];
  citations?: Citation[];
}

// Turn the model's inline [n] markers into in-page links to that message's
// numbered sources, but only for citation numbers we actually have — so a stray
// "[5]" in prose isn't turned into a dead link.
function linkifyCitations(text: string, mi: number, citations?: Citation[]): string {
  if (!citations || citations.length === 0) return text;
  const valid = new Set(citations.map((c) => c.n));
  return text.replace(/\[(\d+)\]/g, (m, d) => {
    const n = parseInt(d, 10);
    return valid.has(n) ? `[${n}](#cite-${mi}-${n})` : m;
  });
}

interface SessionMeta {
  session_id: string;
  chat_name?: string;     // LLM-generated conversation title
  ticker?: string;
  first_msg?: string;     // first user message (fallback title)
  last_active?: string | number;
}

// Stable anonymous id so the backend can track conversations across reloads.
function getAnonId(): string {
  if (typeof window === "undefined") return "";
  let id = localStorage.getItem("era_anon_id");
  if (!id) {
    id = typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : `anon-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    localStorage.setItem("era_anon_id", id);
  }
  return id;
}

// localStorage key for the active (in-progress) conversation, scoped per ticker
// so each stock keeps its own thread and the general chat keeps its own.
const activeKey = (t: string) => `era_chat_active_${t || "GLOBAL"}`;

// In-flight chat sends survive the drawer closing / page navigation: the request
// runs at module scope and writes its result straight to localStorage, and this
// store keeps the "thinking…" indicator alive across remounts so a reopened chat
// shows the answer when it lands.
const _chatPending = { keys: new Set<string>(), listeners: new Set<() => void>() };
function _emitChat() { _chatPending.listeners.forEach((l) => l()); }
function _persistChat(key: string, payload: unknown) {
  try { localStorage.setItem(key, JSON.stringify(payload)); } catch { /* ignore */ }
}

// The backend stores timestamps as Unix *seconds* (floats). Feeding those raw to
// new Date() (which expects milliseconds) lands every chat on ~Jan 1970, which is
// why they all read "21 Jan". Detect seconds vs ms vs ISO and format the real date.
function fmtChatDate(v?: string | number): string {
  if (v === undefined || v === null || v === "") return "";
  let ms: number;
  if (typeof v === "number") {
    ms = v < 1e12 ? v * 1000 : v;
  } else if (/^\d+(\.\d+)?$/.test(v.trim())) {
    const n = parseFloat(v);
    ms = n < 1e12 ? n * 1000 : n;     // seconds → ms
  } else {
    ms = Date.parse(v);               // ISO string
  }
  if (!Number.isFinite(ms)) return "";
  const d = new Date(ms);
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleDateString("en-GB", sameYear
    ? { day: "numeric", month: "short" }
    : { day: "numeric", month: "short", year: "numeric" });
}

export function AgentChatBox({
  ticker = "", initialQuestion = "", fill = false, withHistory = false, onTickerChange,
}: { ticker?: string; initialQuestion?: string; fill?: boolean; withHistory?: boolean; onTickerChange?: (t: string) => void }) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [sources, setSources] = useState<string[]>([]);
  // The company the *conversation* is about. Defaults to the page ticker, but a
  // loaded past chat (e.g. a CG Power chat opened from the Pidilite dashboard)
  // adopts its own ticker so retrieval/valuation use the right company's docs.
  const [chatTicker, setChatTicker] = useState(ticker);
  const [input, setInput] = useState(initialQuestion);
  const [isLoading, setIsLoading] = useState(false);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [history, setHistory] = useState<SessionMeta[]>([]);
  const sessionIdRef = useRef<string>("");
  const newChatRef = useRef<boolean>(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const lastAnswerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const last = messages[messages.length - 1];
    // When an answer finishes, bring the *top* of that answer into view so the
    // reader starts at the beginning of it — not pinned to the end. While the
    // user is sending / the assistant is thinking, keep following the bottom.
    if (last && last.role === "assistant" && !isLoading && lastAnswerRef.current) {
      lastAnswerRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
    } else if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, isLoading]);

  // Fire-and-forget: close the active session so memory extraction runs.
  // Uses sendBeacon so it survives tab close (browser queues it even during unload).
  function endSession() {
    const sid = sessionIdRef.current;
    if (!sid) return;
    const body = JSON.stringify({ session_id: sid, ticker, anon_id: getAnonId() });
    const sent = typeof navigator !== "undefined" && navigator.sendBeacon
      ? navigator.sendBeacon("/api/era/chat/end_session", new Blob([body], { type: "application/json" }))
      : false;
    // Fallback for browsers that block sendBeacon (e.g. Firefox with strict tracking protection)
    if (!sent) {
      fetch("/api/era/chat/end_session", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body, keepalive: true, credentials: "include",
      }).catch(() => {});
    }
  }

  // End session when the browser tab is closed or the page is refreshed.
  useEffect(() => {
    const handler = () => endSession();
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ticker]);


  // Recent-chats list (server-persisted).
  const loadHistory = useCallback(async () => {
    if (!withHistory) return;
    try {
      const r = await api.get<{ sessions?: SessionMeta[] }>(
        `/api/era/history?anon_id=${encodeURIComponent(getAnonId())}&limit=30`,
      );
      setHistory(Array.isArray(r.sessions) ? r.sessions : []);
    } catch { /* non-fatal */ }
  }, [withHistory]);

  // Restore the active conversation for this ticker (survives close / navigation).
  useEffect(() => {
    try {
      const raw = localStorage.getItem(activeKey(ticker));
      if (raw) {
        const s = JSON.parse(raw);
        setMessages(Array.isArray(s.messages) ? s.messages : []);
        setSources(Array.isArray(s.sources) ? s.sources : []);
        // A restored conversation keeps the company it was actually about.
        setChatTicker((s.chatTicker || ticker || "").toUpperCase());
        sessionIdRef.current = s.sessionId || "";
        newChatRef.current = !(s.messages && s.messages.length);
        setSuggestions([]);
        return;
      }
    } catch { /* ignore */ }
    setChatTicker(ticker);   // fresh page → conversation is about the page ticker
    setMessages([]); setSources([]); setSuggestions([]);
    sessionIdRef.current = ""; newChatRef.current = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ticker]);

  // Surface the active conversation's company to the parent (e.g. the floating
  // chat header) so it never shows a stale page ticker.
  useEffect(() => { onTickerChange?.(chatTicker); }, [chatTicker, onTickerChange]);

  // Persist the active conversation as it changes.
  useEffect(() => {
    try {
      if (messages.length === 0 && !sessionIdRef.current) {
        localStorage.removeItem(activeKey(ticker));
      } else {
        localStorage.setItem(activeKey(ticker), JSON.stringify({ messages, sources, sessionId: sessionIdRef.current, chatTicker }));
      }
    } catch { /* ignore */ }
  }, [messages, sources, ticker, chatTicker]);

  useEffect(() => { loadHistory(); }, [loadHistory]);

  // Pre-fill the composer from a deep link (e.g. an "Ask Intrynsic" button).
  useEffect(() => { if (initialQuestion) setInput(initialQuestion); }, [initialQuestion, ticker]);

  // Inline [n] citations link to #cite-… anchors inside the (collapsed) Sources
  // disclosure — open it and scroll so the jump still works.
  useEffect(() => {
    const onHash = () => {
      const id = window.location.hash.slice(1);
      if (!id) return;
      const el = document.getElementById(id);
      const det = el?.closest("details") as HTMLDetailsElement | null;
      if (det && !det.open) det.open = true;
      el?.scrollIntoView({ block: "center", behavior: "smooth" });
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  // Stay in sync with a background send that may have started before this mount
  // (e.g. the user closed the drawer mid-request, then reopened it): refresh the
  // "thinking" indicator, and when the request settles pull the answer from storage.
  const isLoadingRef = useRef(false);
  isLoadingRef.current = isLoading;
  const [, _bumpPending] = useState(0);
  useEffect(() => {
    const onPending = () => {
      _bumpPending((n) => n + 1);
      if (isLoadingRef.current) return;   // our own send updates state directly
      try {
        const raw = localStorage.getItem(activeKey(ticker));
        if (!raw) return;
        const s = JSON.parse(raw);
        if (Array.isArray(s.messages)) setMessages(s.messages);
        setSources(Array.isArray(s.sources) ? s.sources : []);
        if (s.sessionId) sessionIdRef.current = s.sessionId;
      } catch { /* ignore */ }
    };
    _chatPending.listeners.add(onPending);
    return () => { _chatPending.listeners.delete(onPending); };
  }, [ticker]);

  // True while either this component's own send OR a background send for this
  // conversation is in flight — keeps the typing indicator alive across remounts.
  const showThinking = isLoading || _chatPending.keys.has(activeKey(ticker));

  function startNewChat() {
    setMessages([]); setSources([]); setInput(""); setSuggestions([]);
    setChatTicker(ticker);
    sessionIdRef.current = ""; newChatRef.current = true;
    try { localStorage.removeItem(activeKey(ticker)); } catch { /* ignore */ }
  }

  // Load a past conversation from the server into the chat view. We pass the
  // session's own ticker so follow-ups + retrieval target that company's docs.
  const loadSession = async (id: string, sessTicker?: string) => {
    if (isLoading) return;
    setIsLoading(true);
    try {
      const r = await api.get<{ session_id?: string; ticker?: string; messages?: { role: string; content: string }[] }>(
        `/api/era/session/${encodeURIComponent(id)}?anon_id=${encodeURIComponent(getAnonId())}`,
      );
      const msgs: Message[] = (r.messages || []).map((m) => ({
        role: m.role === "user" ? "user" : "assistant",
        message: m.content,
      }));
      // The server's stored ticker is authoritative; fall back to the list hint
      // or the page ticker only if it's missing.
      const convoTicker = (r.ticker || sessTicker || ticker || "").toUpperCase();
      setMessages(msgs);
      setSources([]); setSuggestions([]);
      setChatTicker(convoTicker);
      sessionIdRef.current = r.session_id || id;
      newChatRef.current = false;
      // Refresh follow-up suggestions against THIS conversation's company.
      if (convoTicker) fetchSuggestions(convoTicker);
    } catch { /* non-fatal */ } finally { setIsLoading(false); }
  };

  const fetchSuggestions = async (forTicker?: string) => {
    const t = forTicker ?? chatTicker;
    try {
      const r = await api.get<{ questions?: string[] }>(
        `/api/era/suggested_questions?ticker=${encodeURIComponent(t)}&anon_id=${encodeURIComponent(getAnonId())}`,
      );
      setSuggestions(Array.isArray(r.questions) ? r.questions.slice(0, 4) : []);
    } catch { /* non-fatal */ }
  };

  const handleSend = async (override?: string) => {
    const text = (override ?? input).trim();
    if (!text || isLoading || _chatPending.keys.has(activeKey(ticker))) return;

    // Guests get a small daily allowance of AI research questions; past it, we
    // nudge a free signup instead of running another (metered) AI call.
    if (!consumeGuestQuota("ai_research")) {
      setInput("");
      setMessages((prev) => [
        ...prev,
        { role: "user", message: text },
        { role: "assistant", error: true, message: "You've used today's free AI research questions for guests. Create a free account to keep going — it takes about 20 seconds, and your chats and watchlist get saved. Sign up at /signup." },
      ]);
      return;
    }

    const key = activeKey(ticker);
    const userMessage: Message = { role: "user", message: text };
    const priorHistory = messages.filter((m) => !m.error).map((m) => ({ role: m.role, content: m.message }));
    const baseMessages = [...messages, userMessage];

    setMessages(baseMessages);
    setInput("");
    setSuggestions([]);
    setIsLoading(true);
    _chatPending.keys.add(key); _emitChat();   // request now runs independent of this component

    try {
      const data = await api.post<ChatResponse>("/api/era/chat", {
        ticker: chatTicker, message: text, history: priorHistory,
        anon_id: getAnonId(), session_id: sessionIdRef.current, new_chat: newChatRef.current,
      });
      newChatRef.current = false;
      if (data.session_id) sessionIdRef.current = data.session_id;
      const assistantMsg: Message = { role: "assistant", message: data.response, citations: data.citations || [] };
      const finalMessages = [...baseMessages, assistantMsg];
      const finalSources = data.doc_sources || [];
      // Write straight to storage so the answer is never lost if this component was
      // unmounted (drawer closed / navigated away) while the request was running.
      _persistChat(key, { messages: finalMessages, sources: finalSources, sessionId: sessionIdRef.current, chatTicker });
      setSources(finalSources);
      setMessages(finalMessages);
      fetchSuggestions();
      loadHistory();   // refresh the recent-chats list (titles/timestamps)
    } catch (err) {
      console.error("era chat failed:", err);
      const errMsg: Message = { role: "assistant", message: "I couldn't generate a response just now. Please try again in a moment.", error: true };
      const finalMessages = [...baseMessages, errMsg];
      _persistChat(key, { messages: finalMessages, sources, sessionId: sessionIdRef.current, chatTicker });
      setMessages(finalMessages);
    } finally {
      _chatPending.keys.delete(key); _emitChat();
      setIsLoading(false);
    }
  };

  return (
    <div className={cn(
      "overflow-hidden flex flex-col lg:flex-row",
      fill
        ? "h-full w-full"
        : cn("glass-card rounded-xl animate-fade-in-delay-3 transition-[height] duration-300", messages.length > 0 ? "h-[72vh] min-h-[520px]" : "h-[440px]"),
    )}>
      {/* Recent-chats rail */}
      {withHistory && (
        <aside className="hidden lg:flex w-56 shrink-0 flex-col border-r border-border/50 bg-secondary/20">
          <div className="p-3">
            <button
              onClick={startNewChat}
              className="w-full flex items-center justify-center gap-2 rounded-lg bg-accent text-accent-foreground py-2 text-sm font-medium hover:bg-accent/90 transition-colors"
            >
              <Plus className="h-4 w-4" /> New chat
            </button>
          </div>
          <p className="px-3 pb-2 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">Recent chats</p>
          <div className="flex-1 overflow-y-auto px-2 pb-3 space-y-1">
            {history.length === 0 && <p className="px-2 text-xs text-muted-foreground">No past chats yet.</p>}
            {history.map((s) => (
              <button
                key={s.session_id}
                onClick={() => loadSession(s.session_id, s.ticker)}
                className={cn(
                  "w-full text-left rounded-lg px-3 py-2 transition-colors hover:bg-secondary/60",
                  sessionIdRef.current === s.session_id && "bg-secondary/60",
                )}
              >
                <p className="text-xs font-medium truncate flex items-center gap-1.5">
                  <MessageSquare className="h-3 w-3 shrink-0 text-muted-foreground" />
                  {s.chat_name || s.first_msg || (s.ticker ? `${s.ticker} chat` : "Chat")}
                </p>
                {fmtChatDate(s.last_active) && (
                  <p className="mt-0.5 pl-4 text-[10px] text-muted-foreground">
                    {fmtChatDate(s.last_active)}
                  </p>
                )}
              </button>
            ))}
          </div>
        </aside>
      )}

      {/* Chat Section */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Header */}
        <div className="flex items-center gap-3 border-b border-border/50 p-4">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent/20 text-accent">
            <Bot className="h-5 w-5" />
          </div>
          <div>
            <h3 className="font-semibold flex items-center gap-2">ERA Research<Sparkles className="h-4 w-4 text-accent" /></h3>
            <p className="text-xs text-muted-foreground">RAG-powered research assistant</p>
          </div>
          {!withHistory && (
            <button
              onClick={startNewChat}
              disabled={showThinking || messages.length === 0}
              className="ml-auto flex items-center gap-1.5 rounded-lg border border-border/60 px-3 py-1.5 text-xs font-medium text-muted-foreground hover:bg-accent/10 hover:text-accent hover:border-accent/40 transition-colors disabled:opacity-40"
              title="Start a new conversation"
            >
              <Plus className="h-3.5 w-3.5" /> New chat
            </button>
          )}
          <Badge variant="outline" className={cn("border-emerald-500/30 text-emerald-600 dark:text-emerald-500 text-xs hidden sm:inline-flex", withHistory && "ml-auto")}>
            <span className="mr-1.5 h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />Online
          </Badge>
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto p-4" ref={scrollRef}>
          <div className="space-y-4">
            {messages.length === 0 && !showThinking && (
              <div className="flex h-full flex-col items-center justify-center py-10 text-center text-muted-foreground">
                <Sparkles className="mb-3 h-8 w-8 text-accent/60" />
                <p className="text-sm font-medium">Ask Intrynsic about {ticker ? ticker : "any stock"}</p>
                <p className="mt-1 text-xs">Earnings, valuation, financials, or market analysis.</p>
              </div>
            )}
            {messages.map((msg, index) => (
              <div
                key={index}
                ref={msg.role === "assistant" && index === messages.length - 1 ? lastAnswerRef : undefined}
                className={cn("flex gap-3 scroll-mt-4", msg.role === "user" ? "justify-end" : "justify-start")}
              >
                {msg.role === "assistant" && (
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent/20 text-accent"><Bot className="h-4 w-4" /></div>
                )}
                <div className={cn(
                  "rounded-2xl px-4 py-3 text-sm",
                  // Assistant answers are long analysis — let them use the width;
                  // keep user prompts compact.
                  msg.role === "user" ? "max-w-[80%]" : "max-w-[92%]",
                  msg.role === "user"
                    ? "bg-primary text-primary-foreground rounded-br-md"
                    : msg.error
                      ? "bg-destructive/10 border border-destructive/30 text-destructive rounded-bl-md"
                      : "bg-secondary/50 border border-border/50 rounded-bl-md",
                )}>
                  {msg.role === "assistant" && !msg.error
                    ? <Markdown>{linkifyCitations(msg.message, index, msg.citations)}</Markdown>
                    : <div className="whitespace-pre-wrap leading-relaxed">{msg.message}</div>}

                  {msg.role === "assistant" && !msg.error && msg.citations && msg.citations.length > 0 && (() => {
                    const types = Array.from(new Set(
                      msg.citations!.map((c) => String(c.label || "")
                        .replace(/\s*[—–-].*$/, "")   // drop trailing quote/description
                        .replace(/\s*\(?\d.*$/, "")    // drop years / dates
                        .replace(/\s*FY.*$/i, "")       // drop FYxxxx
                        .trim())
                        .filter(Boolean)
                    )).slice(0, 3).join(", ");
                    return (
                      <details className="group mt-3">
                        <summary className="flex cursor-pointer select-none list-none items-center gap-2 text-xs text-muted-foreground [&::-webkit-details-marker]:hidden">
                          <ChevronRight className="h-3.5 w-3.5 shrink-0 transition-transform group-open:rotate-90" />
                          <FileText className="h-3.5 w-3.5 shrink-0 text-primary" />
                          <span className="font-medium text-foreground/80">{msg.citations!.length} source{msg.citations!.length > 1 ? "s" : ""}</span>
                          {types && <span className="truncate text-muted-foreground">· {types}</span>}
                        </summary>
                        <ol className="mt-2 space-y-1 border-t border-border/40 pt-2">
                          {msg.citations!.map((c) => (
                            <li key={c.n} id={`cite-${index}-${c.n}`} className="flex gap-2 text-xs leading-snug scroll-mt-24 target:bg-primary/10 rounded">
                              <span className="shrink-0 font-mono font-semibold text-primary">[{c.n}]</span>
                              <span className="text-muted-foreground">
                                {c.url
                                  ? <a href={c.url} target="_blank" rel="noopener noreferrer" className="font-medium text-primary hover:underline">{c.label}</a>
                                  : <span className="font-medium text-foreground/80">{c.label}</span>}
                                {c.snippet ? <> — “{c.snippet}”</> : null}
                              </span>
                            </li>
                          ))}
                        </ol>
                      </details>
                    );
                  })()}
                </div>
                {msg.role === "user" && (
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/20 text-primary"><User className="h-4 w-4" /></div>
                )}
              </div>
            ))}
            {showThinking && (
              <div className="flex gap-3" aria-label="Intrynsic is thinking">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent/20 text-accent"><Bot className="h-4 w-4" /></div>
                <div className="flex items-center gap-1.5 rounded-xl bg-secondary/40 border border-border/40 px-3.5 py-3">
                  <span className="h-1.5 w-1.5 rounded-full bg-accent animate-chat-dot" />
                  <span className="h-1.5 w-1.5 rounded-full bg-accent animate-chat-dot [animation-delay:0.15s]" />
                  <span className="h-1.5 w-1.5 rounded-full bg-accent animate-chat-dot [animation-delay:0.3s]" />
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Follow-up suggestions — single horizontally-scrollable row so they
            never stack into a tall band that squeezes the conversation. */}
        {suggestions.length > 0 && !showThinking && (
          <div className="shrink-0 px-4 pt-3 flex gap-2 overflow-x-auto pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {suggestions.map((q, i) => (
              <button key={i} onClick={() => handleSend(q)} title={q}
                className="shrink-0 max-w-[280px] truncate rounded-full border border-accent/30 bg-accent/5 px-3 py-1.5 text-xs text-left text-accent hover:bg-accent/15 transition-colors">
                {q}
              </button>
            ))}
          </div>
        )}

        {/* SEBI disclaimer */}
        <div className="border-t border-border/50 bg-destructive/5 px-4 py-2 text-center text-[11px] text-muted-foreground">
          ⚠ Intrynsic provides data-based analysis only. Always consult a SEBI-registered investment advisor before making investment decisions.
        </div>

        {/* Input */}
        <div className="border-t border-border/50 p-4">
          <div className="flex gap-2">
            <Input
              placeholder="Ask about earnings, financials, or market analysis..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSend()}
              className="flex-1 bg-secondary/50 border-border/50 focus:border-accent/50 focus:ring-accent/20"
            />
            <Button onClick={() => handleSend()} disabled={!input.trim() || showThinking} className="bg-accent hover:bg-accent/90 text-accent-foreground glow-ai">
              <Send className="h-4 w-4" />
            </Button>
          </div>
          <p className="mt-2 text-[10px] text-muted-foreground">
            AI analysis based on Annual Reports, Concall Transcripts &amp; Corporate Filings
          </p>
        </div>
      </div>

      {/* The old right-hand "Referenced Sources" panel was removed — sources now
          appear inline under each answer as numbered, clickable citations. */}
    </div>
  );
}
