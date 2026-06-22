"use client";

import { useRef, useState, useEffect } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Bot, User, Send, Loader2, Download, Mail, Sparkles, AlertTriangle } from "lucide-react";
import { Markdown } from "@/components/markdown";

const API = process.env.NEXT_PUBLIC_API_URL || "";

interface Msg { role: "user" | "assistant"; text: string; error?: boolean; }

export function AnalystFriend({ ticker = "" }: { ticker?: string }) {
  const [session, setSession] = useState<any>(null);     // start response (session_id, ivs, ...)
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [starting, setStarting] = useState(false);
  const [sending, setSending] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const [emailMsg, setEmailMsg] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  // Reset when the ticker changes
  useEffect(() => { setSession(null); setMessages([]); setStartError(null); setEmailMsg(null); }, [ticker]);
  useEffect(() => { if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight; }, [messages]);

  async function start() {
    setStarting(true); setStartError(null);
    try {
      const res = await fetch(`${API}/api/analyst-friend/start`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ticker: ticker.toUpperCase() }),
      });
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || data.detail || "Couldn't start the analyst session.");
      setSession(data);
      setMessages(data.message ? [{ role: "assistant", text: data.message }] : []);
    } catch (e: any) {
      setStartError(e.message || "Couldn't start the analyst session.");
    } finally {
      setStarting(false);
    }
  }

  async function send() {
    if (!input.trim() || sending || !session) return;
    const text = input.trim();
    setInput("");
    setMessages((m) => [...m, { role: "user", text }]);
    setSending(true);
    try {
      const res = await fetch(`${API}/api/analyst-friend/chat`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: session.session_id, message: text }),
      });
      const data = await res.json();
      if (data.error) throw new Error(data.error);
      setMessages((m) => [...m, { role: "assistant", text: data.message }]);
    } catch {
      setMessages((m) => [...m, { role: "assistant", text: "The analyst is busy right now — please try again.", error: true }]);
    } finally {
      setSending(false);
    }
  }

  async function emailReport() {
    if (!session) return;
    setEmailMsg("Sending…");
    try {
      const res = await fetch(`${API}/api/analyst-friend/send`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: session.session_id }),
      });
      const data = await res.json();
      setEmailMsg(res.ok && !data.error ? "Report sent to the configured email." : (data.error || "Couldn't send the report."));
    } catch {
      setEmailMsg("Couldn't send the report.");
    }
  }

  // ── Pre-start CTA ──
  if (!session) {
    return (
      <div className="glass-card rounded-xl p-10 text-center space-y-4">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-accent/20 text-accent"><Bot className="h-6 w-6" /></div>
        <div>
          <h3 className="text-lg font-semibold">AI Analyst Friend</h3>
          <p className="text-sm text-muted-foreground mt-1 max-w-md mx-auto">
            Runs a full valuation on {ticker || "this stock"}, builds an Excel report, and opens a conversation with an AI analyst you can question. Takes ~5–20 seconds.
          </p>
        </div>
        {startError && <p className="text-sm text-destructive flex items-center justify-center gap-2"><AlertTriangle className="h-4 w-4" />{startError}</p>}
        <Button onClick={start} disabled={!ticker || starting} className="bg-accent hover:bg-accent/90 text-accent-foreground font-semibold">
          {starting ? <span className="flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Analyzing…</span>
            : <span className="flex items-center gap-2"><Sparkles className="h-4 w-4" /> Start AI Analyst</span>}
        </Button>
      </div>
    );
  }

  // ── Active session ──
  const upside = Number(session.upside || 0);
  return (
    <div className="space-y-4">
      {/* Summary header */}
      <div className="glass-card rounded-xl p-5 flex flex-wrap items-center gap-x-8 gap-y-2">
        <div>
          <div className="text-xs uppercase text-muted-foreground">Company</div>
          <div className="font-semibold">{session.company_name} ({session.ticker})</div>
        </div>
        <div><div className="text-xs uppercase text-muted-foreground">Avg IV</div><div className="font-mono">₹{Number(session.iv_avg || 0).toLocaleString()}</div></div>
        <div><div className="text-xs uppercase text-muted-foreground">CMP</div><div className="font-mono">₹{Number(session.current_price || 0).toLocaleString()}</div></div>
        <div><div className="text-xs uppercase text-muted-foreground">Gap to FV est.</div><div className={cn("font-bold", upside >= 0 ? "text-green-500" : "text-destructive")}>{upside > 0 ? "+" : ""}{upside.toFixed(1)}%</div></div>
        <div className="ml-auto flex items-center gap-2">
          <Button variant="outline" size="sm" className="gap-1.5" asChild>
            <a href={`${API}/api/analyst-friend/excel/${encodeURIComponent(session.session_id)}`} target="_blank" rel="noopener noreferrer"><Download className="h-4 w-4" /> Excel</a>
          </Button>
          <Button variant="outline" size="sm" className="gap-1.5" onClick={emailReport}><Mail className="h-4 w-4" /> Email report</Button>
        </div>
      </div>
      {emailMsg && <p className="text-xs text-muted-foreground">{emailMsg}</p>}

      {/* Conversation */}
      <div className="glass-card rounded-xl flex flex-col h-[520px]">
        <div ref={scrollRef} className="flex-1 overflow-y-auto p-4 space-y-4">
          {messages.map((m, i) => (
            <div key={i} className={cn("flex gap-3", m.role === "user" ? "justify-end" : "justify-start")}>
              {m.role === "assistant" && <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent/20 text-accent"><Bot className="h-4 w-4" /></div>}
              <div className={cn("max-w-[80%] rounded-2xl px-4 py-3 text-sm leading-relaxed",
                m.role === "user" ? "bg-primary text-primary-foreground rounded-br-md"
                  : m.error ? "bg-destructive/10 border border-destructive/30 text-destructive rounded-bl-md"
                    : "bg-secondary/50 border border-border/50 rounded-bl-md")}>
                {m.role === "assistant" && !m.error
                  ? <Markdown>{m.text}</Markdown>
                  : <span className="whitespace-pre-wrap">{m.text}</span>}
              </div>
              {m.role === "user" && <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/20 text-primary"><User className="h-4 w-4" /></div>}
            </div>
          ))}
          {sending && <div className="flex gap-3"><div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent/20 text-accent"><Bot className="h-4 w-4" /></div>
            <div className="flex items-center gap-2 rounded-2xl bg-secondary/50 border border-border/50 px-4 py-3"><Loader2 className="h-4 w-4 animate-spin text-accent" /><span className="text-sm text-muted-foreground">Thinking…</span></div></div>}
        </div>
        <div className="border-t border-border/50 p-4 flex gap-2">
          <Input placeholder="Ask — e.g. why is the stock rising despite soft results? what are the risks?" value={input}
            onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => e.key === "Enter" && send()}
            className="flex-1 bg-secondary/50" />
          <Button onClick={send} disabled={!input.trim() || sending} className="bg-accent hover:bg-accent/90 text-accent-foreground"><Send className="h-4 w-4" /></Button>
        </div>
      </div>
    </div>
  );
}
