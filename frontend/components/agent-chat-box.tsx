"use client";

import { useState, useRef, useEffect } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Markdown } from "@/components/markdown";
import {
  Bot,
  User,
  Send,
  FileText,
  Sparkles,
  Plus,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";

interface Message {
  role: "user" | "assistant";
  message: string;
  error?: boolean;
}

interface ChatResponse {
  response: string;
  messages: string[];
  session_id: string | null;
  doc_sources: string[];
}

// Persist a stable anonymous id in localStorage so the backend can track
// the conversation across reloads. Generated lazily on the client only.
function getAnonId(): string {
  if (typeof window === "undefined") return "";
  let id = localStorage.getItem("era_anon_id");
  if (!id) {
    id =
      typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : `anon-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    localStorage.setItem("era_anon_id", id);
  }
  return id;
}

export function AgentChatBox({ ticker = "", initialQuestion = "", fill = false }: { ticker?: string; initialQuestion?: string; fill?: boolean }) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [sources, setSources] = useState<string[]>([]);
  const [input, setInput] = useState(initialQuestion);
  const [isLoading, setIsLoading] = useState(false);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const sessionIdRef = useRef<string>("");
  const newChatRef = useRef<boolean>(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  // Reset session when the ticker changes.
  useEffect(() => { startNewChat(); /* eslint-disable-next-line */ }, [ticker]);

  // Pre-fill the composer from a deep link (e.g. an "Ask Intrynsic" button).
  // Runs after the reset above so the question survives.
  useEffect(() => { if (initialQuestion) setInput(initialQuestion); }, [initialQuestion, ticker]);

  function startNewChat() {
    setMessages([]);
    setSources([]);
    setInput("");
    setSuggestions([]);
    sessionIdRef.current = "";
    newChatRef.current = true;
  }

  // AI-generated follow-up questions for the current session.
  const fetchSuggestions = async () => {
    try {
      const r = await api.get<{ questions?: string[] }>(
        `/api/era/suggested_questions?ticker=${encodeURIComponent(ticker)}&anon_id=${encodeURIComponent(getAnonId())}`,
      );
      setSuggestions(Array.isArray(r.questions) ? r.questions.slice(0, 4) : []);
    } catch { /* non-fatal */ }
  };

  const handleSend = async (override?: string) => {
    const text = (override ?? input).trim();
    if (!text || isLoading) return;

    const userMessage: Message = { role: "user", message: text };
    // Prior turns (before this new user message) for the backend history.
    const history = messages
      .filter((m) => !m.error)
      .map((m) => ({ role: m.role, content: m.message }));

    setMessages((prev) => [...prev, userMessage]);
    setInput("");
    setSuggestions([]);
    setIsLoading(true);

    try {
      const data = await api.post<ChatResponse>("/api/era/chat", {
        ticker,
        message: text,
        history,
        anon_id: getAnonId(),
        session_id: sessionIdRef.current,
        new_chat: newChatRef.current,
      });
      newChatRef.current = false;
      if (data.session_id) sessionIdRef.current = data.session_id;
      setSources(data.doc_sources || []);
      setMessages((prev) => [
        ...prev,
        { role: "assistant", message: data.response },
      ]);
      fetchSuggestions();
    } catch (err) {
      // Don't surface raw backend/LLM errors (e.g. provider auth failures) to users.
      console.error("era chat failed:", err);
      const msg =
        "I couldn't generate a response just now. Please try again in a moment.";
      setMessages((prev) => [
        ...prev,
        { role: "assistant", message: msg, error: true },
      ]);
    } finally {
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
      {/* Chat Section */}
      <div className={cn("flex-1 flex flex-col", sources.length > 0 && "lg:border-r border-border/50")}>
        {/* Header */}
        <div className="flex items-center gap-3 border-b border-border/50 p-4">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent/20 text-accent">
            <Bot className="h-5 w-5" />
          </div>
          <div>
            <h3 className="font-semibold flex items-center gap-2">
              AI Financial Analyst
              <Sparkles className="h-4 w-4 text-accent" />
            </h3>
            <p className="text-xs text-muted-foreground">
              RAG-powered research assistant
            </p>
          </div>
          <button
            onClick={startNewChat}
            disabled={isLoading || messages.length === 0}
            className="ml-auto flex items-center gap-1.5 rounded-lg border border-border/60 px-3 py-1.5 text-xs font-medium text-muted-foreground hover:bg-accent/10 hover:text-accent hover:border-accent/40 transition-colors disabled:opacity-40"
            title="Start a new conversation"
          >
            <Plus className="h-3.5 w-3.5" /> New chat
          </button>
          <Badge
            variant="outline"
            className="border-emerald-500/30 text-emerald-600 dark:text-emerald-500 text-xs hidden sm:inline-flex"
          >
            <span className="mr-1.5 h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />
            Online
          </Badge>
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto p-4" ref={scrollRef}>
          <div className="space-y-4">
            {messages.length === 0 && !isLoading && (
              <div className="flex h-full flex-col items-center justify-center py-10 text-center text-muted-foreground">
                <Sparkles className="mb-3 h-8 w-8 text-accent/60" />
                <p className="text-sm font-medium">
                  Ask Intrynsic about {ticker ? ticker : "any stock"}
                </p>
                <p className="mt-1 text-xs">
                  Earnings, valuation, financials, or market analysis.
                </p>
              </div>
            )}
            {messages.map((msg, index) => (
              <div
                key={index}
                className={cn(
                  "flex gap-3",
                  msg.role === "user" ? "justify-end" : "justify-start"
                )}
              >
                {msg.role === "assistant" && (
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent/20 text-accent">
                    <Bot className="h-4 w-4" />
                  </div>
                )}
                <div
                  className={cn(
                    "max-w-[80%] rounded-2xl px-4 py-3 text-sm",
                    msg.role === "user"
                      ? "bg-primary text-primary-foreground rounded-br-md"
                      : msg.error
                        ? "bg-destructive/10 border border-destructive/30 text-destructive rounded-bl-md"
                        : "bg-secondary/50 border border-border/50 rounded-bl-md"
                  )}
                >
                  {msg.role === "assistant" && !msg.error
                    ? <Markdown>{msg.message}</Markdown>
                    : <div className="whitespace-pre-wrap leading-relaxed">{msg.message}</div>}
                </div>
                {msg.role === "user" && (
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/20 text-primary">
                    <User className="h-4 w-4" />
                  </div>
                )}
              </div>
            ))}
            {isLoading && (
              <div className="flex gap-3" aria-label="Intrynsic is thinking">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent/20 text-accent">
                  <Bot className="h-4 w-4" />
                </div>
                <div className="flex items-center gap-1.5 rounded-xl bg-secondary/40 border border-border/40 px-3.5 py-3">
                  <span className="h-1.5 w-1.5 rounded-full bg-accent animate-chat-dot" />
                  <span className="h-1.5 w-1.5 rounded-full bg-accent animate-chat-dot [animation-delay:0.15s]" />
                  <span className="h-1.5 w-1.5 rounded-full bg-accent animate-chat-dot [animation-delay:0.3s]" />
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Follow-up suggestions */}
        {suggestions.length > 0 && !isLoading && (
          <div className="px-4 pt-3 flex flex-wrap gap-2">
            {suggestions.map((q, i) => (
              <button
                key={i}
                onClick={() => handleSend(q)}
                className="rounded-full border border-accent/30 bg-accent/5 px-3 py-1.5 text-xs text-left text-accent hover:bg-accent/15 transition-colors"
              >
                {q}
              </button>
            ))}
          </div>
        )}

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
            <Button
              onClick={() => handleSend()}
              disabled={!input.trim() || isLoading}
              className="bg-accent hover:bg-accent/90 text-accent-foreground glow-ai"
            >
              <Send className="h-4 w-4" />
            </Button>
          </div>
          <p className="mt-2 text-[10px] text-muted-foreground">
            AI analysis based on Annual Reports, Concall Transcripts & Corporate Filings
          </p>
        </div>
      </div>

      {/* Sources Panel — only shown when there are referenced documents */}
      {sources.length > 0 && (
        <div className="w-full lg:w-72 border-t lg:border-t-0 border-border/50 bg-secondary/20">
          <div className="p-4 border-b border-border/50">
            <h4 className="font-semibold text-sm flex items-center gap-2">
              <FileText className="h-4 w-4 text-accent" />
              Referenced Sources
            </h4>
            <p className="text-xs text-muted-foreground mt-1">Documents used for analysis</p>
          </div>
          <div className="h-[calc(100%-80px)] overflow-y-auto p-4">
            <div className="flex flex-wrap gap-2">
              {sources.map((source, index) => (
                <Badge
                  key={index}
                  variant="outline"
                  className="border-border/50 bg-secondary/40 text-[11px] font-normal"
                >
                  {source}
                </Badge>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
