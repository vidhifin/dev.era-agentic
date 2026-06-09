"use client";

import { useState, useEffect, useRef } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Markdown } from "@/components/markdown";
import {
  BookOpen, User, Send, FileText,
  ChevronDown, ChevronRight, Loader2,
  AlertCircle, Plus, ExternalLink,
} from "lucide-react";
import { api } from "@/lib/api";

interface DocSource {
  id: number;
  doc_type: string;
  label: string;
  fiscal_year?: number;
  doc_date?: string;
  excerpt: string;
  score: number;
  page?: number;
  url?: string;
  pool: string;
}

interface DocMessage {
  role: "user" | "assistant";
  text: string;
  sources?: DocSource[];
  error?: boolean;
}

interface DocInfo {
  doc_id: string;
  doc_type: string;
  fiscal_year?: number;
  doc_date?: string;
  label: string;
  chunks: number;
  status: string;
}

const DOC_ICON: Record<string, string> = {
  annual_report:  "📄",
  concall:        "🎙️",
  corp_ann:       "📢",
  user_upload:    "📎",
  concall_upload: "🎙️",
  audio:          "🎵",
};

const DOC_LABEL: Record<string, string> = {
  annual_report:  "Annual Report",
  concall:        "Concall",
  corp_ann:       "Corp Announcement",
  user_upload:    "Uploaded",
  concall_upload: "Concall (upload)",
  audio:          "Audio / Video",
};

const STARTERS = [
  "What was the management guidance for revenue growth?",
  "What are the key risk factors mentioned?",
  "Summarise the main business segments and performance.",
  "What is the capital allocation and dividend policy?",
];

export function DocChatBox({ symbol }: { symbol: string }) {
  const [messages, setMessages]   = useState<DocMessage[]>([]);
  const [documents, setDocuments] = useState<DocInfo[]>([]);
  const [hasDocs, setHasDocs]     = useState<boolean | null>(null);
  const [input, setInput]         = useState("");
  const [loading, setLoading]     = useState(false);
  // key = msgIdx * 100 + srcIdx
  const [expanded, setExpanded]   = useState<Set<number>>(new Set());
  const scrollRef = useRef<HTMLDivElement>(null);

  // Reset + fetch doc status whenever symbol changes
  useEffect(() => {
    setMessages([]);
    setExpanded(new Set());
    setDocuments([]);
    if (!symbol) { setHasDocs(null); return; }

    setHasDocs(null);
    api.get<{ has_docs: boolean; doc_count: number }>(`/api/doc-chat/status?symbol=${symbol}`)
      .then(s => {
        setHasDocs(s.has_docs);
        if (s.has_docs) {
          api.get<{ documents: DocInfo[] }>(`/api/doc-chat/documents?symbol=${symbol}`)
            .then(r => setDocuments(r.documents || []))
            .catch(() => {});
        }
      })
      .catch(() => setHasDocs(false));
  }, [symbol]);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [messages]);

  const toggle = (key: number) =>
    setExpanded(prev => {
      const next = new Set(prev);
      next.has(key) ? next.delete(key) : next.add(key);
      return next;
    });

  const handleSend = async (override?: string) => {
    const text = (override ?? input).trim();
    if (!text || loading) return;
    setMessages(prev => [...prev, { role: "user", text }]);
    setInput("");
    setLoading(true);
    try {
      const data = await api.post<{ answer: string; sources: DocSource[] }>(
        "/api/doc-chat",
        { symbol, question: text },
      );
      setMessages(prev => [
        ...prev,
        { role: "assistant", text: data.answer, sources: data.sources || [] },
      ]);
    } catch {
      setMessages(prev => [
        ...prev,
        { role: "assistant", text: "Couldn't retrieve an answer. Please try again.", error: true },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const clearChat = () => { setMessages([]); setExpanded(new Set()); };

  return (
    <div className={cn(
      "glass-card rounded-xl overflow-hidden flex flex-col lg:flex-row transition-[height] duration-300",
      messages.length > 0 ? "h-[80vh] min-h-[560px]" : "h-[600px]",
    )}>
      {/* ── Chat column ─────────────────────────────────────────────────────── */}
      <div className={cn(
        "flex flex-col flex-1 min-w-0",
        documents.length > 0 && "lg:border-r border-border/50",
      )}>
        {/* Header */}
        <div className="flex items-center gap-3 border-b border-border/50 p-4">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent/20 text-accent">
            <BookOpen className="h-5 w-5" />
          </div>
          <div className="flex-1 min-w-0">
            <h3 className="font-semibold text-sm">Document Research</h3>
            <p className="text-xs text-muted-foreground truncate">
              Grounded answers from annual reports &amp; concalls
            </p>
          </div>
          <button
            onClick={clearChat}
            disabled={loading || messages.length === 0}
            className="flex items-center gap-1.5 rounded-lg border border-border/60 px-3 py-1.5 text-xs font-medium text-muted-foreground hover:bg-accent/10 hover:text-accent hover:border-accent/40 transition-colors disabled:opacity-40"
          >
            <Plus className="h-3.5 w-3.5" /> New
          </button>
        </div>

        {/* Messages / empty states */}
        <div className="flex-1 overflow-y-auto p-4" ref={scrollRef}>
          {/* No docs indexed */}
          {hasDocs === false && (
            <div className="flex flex-col items-center justify-center h-full gap-3 text-center py-12">
              <AlertCircle className="h-8 w-8 text-muted-foreground/40" />
              <p className="text-sm font-medium text-muted-foreground">
                No documents indexed for {symbol}
              </p>
              <p className="text-xs text-muted-foreground max-w-xs leading-relaxed">
                Run{" "}
                <code className="bg-secondary/80 px-1.5 py-0.5 rounded text-[11px] font-mono">
                  python3 ingest_company.py {symbol}
                </code>{" "}
                on the server to index annual reports and concalls.
              </p>
            </div>
          )}

          {/* Loading doc status */}
          {hasDocs === null && symbol && (
            <div className="flex items-center justify-center h-full">
              <Loader2 className="h-5 w-5 animate-spin text-accent/60" />
            </div>
          )}

          {/* No symbol selected */}
          {!symbol && (
            <div className="flex flex-col items-center justify-center h-full gap-2 text-center py-12">
              <BookOpen className="h-8 w-8 text-accent/40" />
              <p className="text-sm text-muted-foreground">Select a stock to search its documents</p>
            </div>
          )}

          {/* Starter prompts */}
          {hasDocs && messages.length === 0 && (
            <div className="flex flex-col items-center gap-4 pt-8">
              <div className="text-center">
                <p className="text-sm font-medium">Ask about {symbol}&apos;s filings</p>
                <p className="text-xs text-muted-foreground mt-1">
                  {documents.length} document{documents.length !== 1 ? "s" : ""} indexed
                </p>
              </div>
              <div className="w-full max-w-md space-y-2">
                {STARTERS.map(q => (
                  <button
                    key={q}
                    onClick={() => handleSend(q)}
                    className="w-full text-left text-xs px-3 py-2.5 rounded-xl border border-border/50 hover:border-accent/40 hover:bg-accent/5 transition-colors text-muted-foreground hover:text-foreground"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Conversation */}
          {messages.length > 0 && (
            <div className="space-y-4">
              {messages.map((msg, mi) => (
                <div key={mi} className="space-y-2">
                  {/* Bubble */}
                  <div className={cn("flex gap-3", msg.role === "user" ? "justify-end" : "justify-start")}>
                    {msg.role === "assistant" && (
                      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent/20 text-accent">
                        <BookOpen className="h-4 w-4" />
                      </div>
                    )}
                    <div className={cn(
                      "max-w-[80%] rounded-2xl px-4 py-3 text-sm",
                      msg.role === "user"
                        ? "bg-primary text-primary-foreground rounded-br-md"
                        : msg.error
                          ? "bg-destructive/10 border border-destructive/30 text-destructive rounded-bl-md"
                          : "bg-secondary/50 border border-border/50 rounded-bl-md",
                    )}>
                      {msg.role === "assistant" && !msg.error
                        ? <Markdown>{msg.text}</Markdown>
                        : <div className="whitespace-pre-wrap leading-relaxed">{msg.text}</div>}
                    </div>
                    {msg.role === "user" && (
                      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/20 text-primary">
                        <User className="h-4 w-4" />
                      </div>
                    )}
                  </div>

                  {/* Source citations */}
                  {msg.sources && msg.sources.length > 0 && (
                    <div className="ml-11 space-y-1">
                      {msg.sources.map((src, si) => {
                        const key = mi * 100 + si;
                        return (
                          <div key={si} className="rounded-lg border border-border/40 bg-secondary/20 text-xs overflow-hidden">
                            <button
                              onClick={() => toggle(key)}
                              className="w-full flex items-center gap-2 px-3 py-1.5 text-left hover:bg-accent/5 transition-colors"
                            >
                              <span className="text-accent/70 shrink-0">
                                {expanded.has(key)
                                  ? <ChevronDown className="h-3 w-3" />
                                  : <ChevronRight className="h-3 w-3" />}
                              </span>
                              <span className="text-muted-foreground truncate">
                                {DOC_ICON[src.doc_type] || "📄"}&nbsp;{src.label}
                                {src.fiscal_year ? ` FY${src.fiscal_year}` : ""}
                                {src.page ? ` · p.${src.page}` : ""}
                              </span>
                              <span className="ml-auto text-muted-foreground/50 shrink-0">
                                {Math.round(src.score * 100)}%
                              </span>
                              {src.url && (
                                <a
                                  href={src.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  onClick={e => e.stopPropagation()}
                                  className="shrink-0 text-accent hover:text-accent/80"
                                >
                                  <ExternalLink className="h-3 w-3" />
                                </a>
                              )}
                            </button>
                            {expanded.has(key) && (
                              <div className="px-3 pb-2.5 pt-2 text-muted-foreground leading-relaxed border-t border-border/30">
                                {src.excerpt.length > 420
                                  ? src.excerpt.slice(0, 420) + "…"
                                  : src.excerpt}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              ))}

              {/* Typing indicator */}
              {loading && (
                <div className="flex gap-3">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent/20 text-accent">
                    <BookOpen className="h-4 w-4" />
                  </div>
                  <div className="flex items-center gap-2 rounded-2xl bg-secondary/50 border border-border/50 px-4 py-3 rounded-bl-md">
                    <Loader2 className="h-4 w-4 animate-spin text-accent" />
                    <span className="text-sm text-muted-foreground">Searching documents…</span>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Input */}
        <div className="border-t border-border/50 p-4">
          <div className="flex gap-2">
            <Input
              placeholder={
                !symbol
                  ? "Select a stock first…"
                  : hasDocs
                    ? `Ask about ${symbol}'s documents…`
                    : "No documents indexed for this stock"
              }
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={e => e.key === "Enter" && handleSend()}
              disabled={!hasDocs}
              className="flex-1 bg-secondary/50 border-border/50 focus:border-accent/50 focus:ring-accent/20"
            />
            <Button
              onClick={() => handleSend()}
              disabled={!input.trim() || loading || !hasDocs}
              className="bg-accent hover:bg-accent/90 text-accent-foreground"
            >
              <Send className="h-4 w-4" />
            </Button>
          </div>
          <p className="mt-2 text-[10px] text-muted-foreground">
            Strictly grounded — every answer cites its source document
          </p>
        </div>
      </div>

      {/* ── Documents side-panel ─────────────────────────────────────────────── */}
      {documents.length > 0 && (
        <div className="w-full lg:w-64 xl:w-72 shrink-0 border-t lg:border-t-0 border-border/50 bg-secondary/20 flex flex-col">
          <div className="p-4 border-b border-border/50">
            <h4 className="font-semibold text-sm flex items-center gap-2">
              <FileText className="h-4 w-4 text-accent" />
              Indexed Documents
            </h4>
            <p className="text-xs text-muted-foreground mt-0.5">
              {documents.length} document{documents.length !== 1 ? "s" : ""} available
            </p>
          </div>
          <div className="flex-1 overflow-y-auto p-3 space-y-2">
            {documents.map(doc => (
              <div key={doc.doc_id} className="rounded-lg border border-border/40 bg-secondary/30 px-3 py-2.5">
                <div className="flex items-start gap-2">
                  <span className="mt-0.5 text-sm">{DOC_ICON[doc.doc_type] || "📄"}</span>
                  <span className="text-xs font-medium leading-snug flex-1">{doc.label}</span>
                </div>
                <div className="flex items-center gap-2 mt-1.5">
                  <span className="text-[10px] text-muted-foreground">
                    {DOC_LABEL[doc.doc_type] || doc.doc_type}
                    {doc.fiscal_year ? ` · FY${doc.fiscal_year}` : ""}
                  </span>
                  <span className="ml-auto text-[10px] text-muted-foreground/50">
                    {doc.chunks} chunks
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
