"use client";

import { AppSidebar } from "@/components/app-sidebar";
import { MacroTicker } from "@/components/macro-ticker";
import { AgentChatBox } from "@/components/agent-chat-box";
import { Badge } from "@/components/ui/badge";
import { Bot, Sparkles, FileText, Mic, FileSearch } from "lucide-react";

export default function AIResearchPage() {
  return (
    <div className="min-h-screen bg-background">
      <AppSidebar />
      
      <main className="pl-16 lg:pl-64">
        <MacroTicker />
        
        <div className="p-4 lg:p-6 space-y-6">
          {/* Header */}
          <div className="animate-fade-in">
            <div className="flex items-center gap-3 mb-2">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-accent/20 text-accent glow-ai">
                <Bot className="h-6 w-6" />
              </div>
              <div>
                <h1 className="text-2xl font-bold flex items-center gap-2">
                  AI Agent Research
                  <Sparkles className="h-5 w-5 text-accent" />
                </h1>
                <p className="text-sm text-muted-foreground">
                  RAG-powered financial analysis over company documents
                </p>
              </div>
            </div>
          </div>

          {/* Capabilities */}
          <div className="grid gap-4 sm:grid-cols-3 animate-fade-in-delay-1">
            <div className="glass-card rounded-xl p-4 flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
                <FileText className="h-5 w-5" />
              </div>
              <div>
                <h3 className="font-semibold text-sm">Annual Reports</h3>
                <p className="text-xs text-muted-foreground mt-1">
                  Deep analysis of company annual reports and filings
                </p>
              </div>
            </div>
            <div className="glass-card rounded-xl p-4 flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-accent/10 text-accent">
                <Mic className="h-5 w-5" />
              </div>
              <div>
                <h3 className="font-semibold text-sm">Earnings Calls</h3>
                <p className="text-xs text-muted-foreground mt-1">
                  Transcripts from quarterly conference calls
                </p>
              </div>
            </div>
            <div className="glass-card rounded-xl p-4 flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-chart-4/10 text-chart-4">
                <FileSearch className="h-5 w-5" />
              </div>
              <div>
                <h3 className="font-semibold text-sm">Corporate Filings</h3>
                <p className="text-xs text-muted-foreground mt-1">
                  BSE/NSE announcements and regulatory filings
                </p>
              </div>
            </div>
          </div>

          {/* Example prompts */}
          <div className="glass-card rounded-xl p-4 animate-fade-in-delay-2">
            <p className="text-sm font-medium mb-3">Try asking:</p>
            <div className="flex flex-wrap gap-2">
              {[
                "Summarize the FY24 annual report key highlights",
                "What did management say about margin outlook?",
                "Compare revenue guidance across last 4 quarters",
                "What are the key risk factors mentioned?",
                "Explain the capital expenditure plans",
              ].map((prompt) => (
                <Badge
                  key={prompt}
                  variant="outline"
                  className="cursor-pointer border-border/50 hover:border-accent/50 hover:bg-accent/10 transition-colors text-xs py-1.5"
                >
                  {prompt}
                </Badge>
              ))}
            </div>
          </div>

          {/* Chat Interface */}
          <AgentChatBox />
        </div>
      </main>
    </div>
  );
}
