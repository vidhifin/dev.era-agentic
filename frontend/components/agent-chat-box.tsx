"use client";

import { useState, useRef, useEffect } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import {
  Bot,
  User,
  Send,
  FileText,
  Sparkles,
  ExternalLink,
  Loader2,
} from "lucide-react";
import { aiChatHistory, aiSources } from "@/lib/mock-data";

interface Message {
  role: "user" | "assistant";
  message: string;
}

export function AgentChatBox() {
  const [messages, setMessages] = useState<Message[]>(aiChatHistory);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  const handleSend = () => {
    if (!input.trim() || isLoading) return;

    const userMessage: Message = { role: "user", message: input };
    setMessages((prev) => [...prev, userMessage]);
    setInput("");
    setIsLoading(true);

    // Simulate AI response
    setTimeout(() => {
      const aiResponse: Message = {
        role: "assistant",
        message:
          "Based on my analysis of the financial documents, I'll provide you with a detailed response. The data suggests positive indicators for long-term growth, though there are some near-term challenges to consider regarding market conditions and competitive pressures.\n\n**Key Points:**\n1. Revenue trajectory remains strong\n2. Margin expansion opportunities identified\n3. Market share gains in core segments",
      };
      setMessages((prev) => [...prev, aiResponse]);
      setIsLoading(false);
    }, 1500);
  };

  return (
    <div className="glass-card rounded-xl overflow-hidden animate-fade-in-delay-3 h-[600px] flex flex-col lg:flex-row">
      {/* Chat Section */}
      <div className="flex-1 flex flex-col border-r border-border/50">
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
          <Badge
            variant="outline"
            className="ml-auto border-accent/30 text-accent text-xs"
          >
            <span className="mr-1.5 h-1.5 w-1.5 rounded-full bg-accent animate-pulse" />
            Online
          </Badge>
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto p-4" ref={scrollRef}>
          <div className="space-y-4">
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
                      : "bg-secondary/50 border border-border/50 rounded-bl-md"
                  )}
                >
                  <div className="whitespace-pre-wrap leading-relaxed">
                    {msg.message.split("\n").map((line, i) => {
                      if (line.startsWith("**") && line.endsWith("**")) {
                        return (
                          <p key={i} className="font-semibold mt-2 mb-1">
                            {line.replace(/\*\*/g, "")}
                          </p>
                        );
                      }
                      if (line.match(/^\d+\./)) {
                        return (
                          <p key={i} className="ml-4 text-muted-foreground">
                            {line}
                          </p>
                        );
                      }
                      return line ? <p key={i}>{line}</p> : <br key={i} />;
                    })}
                  </div>
                </div>
                {msg.role === "user" && (
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/20 text-primary">
                    <User className="h-4 w-4" />
                  </div>
                )}
              </div>
            ))}
            {isLoading && (
              <div className="flex gap-3">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent/20 text-accent">
                  <Bot className="h-4 w-4" />
                </div>
                <div className="flex items-center gap-2 rounded-2xl bg-secondary/50 border border-border/50 px-4 py-3 rounded-bl-md">
                  <Loader2 className="h-4 w-4 animate-spin text-accent" />
                  <span className="text-sm text-muted-foreground">
                    Analyzing documents...
                  </span>
                </div>
              </div>
            )}
          </div>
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
            <Button
              onClick={handleSend}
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

      {/* Sources Panel */}
      <div className="w-full lg:w-72 border-t lg:border-t-0 border-border/50 bg-secondary/20">
        <div className="p-4 border-b border-border/50">
          <h4 className="font-semibold text-sm flex items-center gap-2">
            <FileText className="h-4 w-4 text-accent" />
            Referenced Sources
          </h4>
          <p className="text-xs text-muted-foreground mt-1">
            Documents used for analysis
          </p>
        </div>
        <div className="h-[calc(100%-80px)] overflow-y-auto p-4">
          <div className="space-y-3">
            {aiSources.map((source, index) => (
              <div
                key={index}
                className="group rounded-lg border border-border/50 bg-secondary/30 p-3 transition-all hover:border-accent/30 hover:bg-secondary/50 cursor-pointer"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium truncate">{source.name}</p>
                    <div className="mt-1 flex items-center gap-2">
                      <Badge
                        variant="outline"
                        className="text-[10px] border-border/50"
                      >
                        {source.type.toUpperCase()}
                      </Badge>
                      <span className="text-[10px] text-muted-foreground">
                        Pages: {source.pages}
                      </span>
                    </div>
                  </div>
                  <ExternalLink className="h-3.5 w-3.5 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity" />
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
