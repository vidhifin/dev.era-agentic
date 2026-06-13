"use client";

import { useState } from "react";
import { DashboardLayout } from "@/components/dashboard-layout";
import { AgentChatBox } from "@/components/agent-chat-box";
import { Badge } from "@/components/ui/badge";
import { Bot, Sparkles, FileText, Mic, FileSearch, Zap } from "lucide-react";

const CAPABILITIES = [
  { icon: FileSearch, label: "Document RAG",    desc: "Earnings calls, annual reports, DRHP" },
  { icon: FileText,  label: "Financial Q&A",    desc: "Ask anything about any NSE/BSE stock"     },
  { icon: Zap,       label: "Signal Explainer",  desc: "Why Intrynsic flagged a trade setup"         },
  { icon: Mic,       label: "Voice Queries",     desc: "Speak your research question (beta)"   },
];

export default function AIResearchPage() {
  // Deep-link support: /ai-research?ticker=ITC&q=Explain… pre-fills the chat.
  const [deep] = useState(() => {
    if (typeof window === "undefined") return { ticker: "", q: "" };
    const sp = new URLSearchParams(window.location.search);
    return { ticker: (sp.get("ticker") || "").toUpperCase(), q: sp.get("q") || "" };
  });
  return (
    <DashboardLayout
      pageIcon={<Bot className="h-4 w-4" />}
      pageTitle="AI Research Agent"
      showTicker={false}
    >
      <div className="space-y-6">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-start gap-4 sm:justify-between">
          <div className="flex items-center gap-4">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-accent/20 text-accent ring-1 ring-accent/30">
              <Bot className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-2xl font-extrabold tracking-tight flex items-center gap-2">
                AI Research Agent
                <Sparkles className="h-5 w-5 text-accent" />
              </h1>
              <p className="text-sm text-muted-foreground mt-0.5">
                RAG-powered analysis over company documents, filings, and live signals
              </p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2 shrink-0">
            <Badge variant="outline" className="border-emerald-500/30 text-emerald-600 dark:text-emerald-500 text-xs gap-1">
              <span className="relative flex h-1.5 w-1.5">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-500 opacity-75" />
                <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-emerald-500" />
              </span>
              Live
            </Badge>
            <Badge variant="outline" className="border-border text-muted-foreground text-xs">
              Sentiment NLP
            </Badge>
            <Badge variant="outline" className="border-border text-muted-foreground text-xs">
              Deep Reasoning
            </Badge>
          </div>
        </div>

        {/* Capability chips */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {CAPABILITIES.map(({ icon: Icon, label, desc }) => (
            <div key={label} className="glass-card rounded-xl p-3 flex flex-col gap-1.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent/10 text-accent">
                <Icon className="h-4 w-4" />
              </div>
              <p className="text-xs font-semibold">{label}</p>
              <p className="text-[11px] text-muted-foreground leading-snug">{desc}</p>
            </div>
          ))}
        </div>

        {/* Chat */}
        <AgentChatBox ticker={deep.ticker} initialQuestion={deep.q} />
      </div>
    </DashboardLayout>
  );
}
