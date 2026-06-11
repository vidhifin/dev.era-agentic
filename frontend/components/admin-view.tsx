"use client";

import { useState, useEffect } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ShieldCheck, CheckCircle2, XCircle, Clock, RefreshCw, Send, Search, Download, AlertTriangle } from "lucide-react";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

type FeedbackItem = {
  id: number;
  ticker: string;
  company_name: string;
  model_name: string;
  field_name: string;
  current_value: string;
  suggested_value: string;
  note: string;
  reviewer_note: string;
  status: "pending" | "approved" | "rejected";
  submitted_at: string;
};

export function AdminView() {
  const [feedback, setFeedback] = useState<FeedbackItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState("");
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [isGenerating, setIsGenerating] = useState(false);
  const [claudePrompt, setClaudePrompt] = useState("");

  const API = process.env.NEXT_PUBLIC_API_URL || "";

  useEffect(() => {
    fetchFeedback();
  }, []);

  const fetchFeedback = async () => {
    setIsLoading(true);
    setErrorMsg("");
    try {
      const res = await fetch(`${API}/api/feedback`);
      const data = await res.json();
      if (res.ok) {
        setFeedback(data.items || []);
      } else {
        setErrorMsg(data.detail || data.error || "Failed to fetch feedback");
      }
    } catch (e: any) {
      console.error(e);
      setErrorMsg("Failed to connect to the backend server. Make sure it is running.");
    } finally {
      setIsLoading(false);
    }
  };

  const handleReview = async (id: number, status: "approved" | "rejected") => {
    const reviewerNote = prompt("Add a reviewer note (optional):") || "";
    try {
      const res = await fetch(`${API}/api/feedback/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status, reviewer_note: reviewerNote }),
      });
      if (res.ok) {
        setFeedback(prev => prev.map(f => f.id === id ? { ...f, status, reviewer_note: reviewerNote } : f));
      } else {
        alert("Failed to update feedback status");
      }
    } catch (e) {
      console.error(e);
      alert("Error connecting to server to update feedback");
    }
  };

  const handleGeneratePrompt = () => {
    setIsGenerating(true);
    setTimeout(() => {
      const approvedItems = feedback.filter(f => f.status === "approved");
      let prompt = "=== Intrynsic Equity Analyst — Approved Analyst Feedback ===\n";
      prompt += `Generated: ${new Date().toLocaleString()}\n`;
      prompt += `Items: ${approvedItems.length}\n\n`;
      prompt += "Please review the following approved feedback from our equity research analyst and propose changes to the valuation models accordingly.\n";
      prompt += "For each item, explain what you would change and why before making any edits.\n\n";
      
      approvedItems.forEach((item, i) => {
        prompt += `[${i+1}] ${item.ticker} — ${item.model_name}\n`;
        if (item.field_name) prompt += `    Field:     ${item.field_name}\n`;
        if (item.current_value) prompt += `    Current:   ${item.current_value}\n`;
        if (item.suggested_value) prompt += `    Suggested: ${item.suggested_value}\n`;
        prompt += `    Note: ${item.note}\n`;
        if (item.reviewer_note) prompt += `    Owner note: ${item.reviewer_note}\n\n`;
      });
      
      setClaudePrompt(prompt);
      setIsGenerating(false);
    }, 1000);
  };

  const handleExport = () => {
    window.open(`${API}/api/feedback/export/csv`, "_blank");
  };

  const pendingCount = feedback.filter(f => f.status === "pending").length;
  const approvedCount = feedback.filter(f => f.status === "approved").length;
  const rejectedCount = feedback.filter(f => f.status === "rejected").length;

  const filteredFeedback = feedback.filter(f => {
    if (filter !== "all" && f.status !== filter) return false;
    const searchLower = search.toLowerCase();
    if (search && !(f.ticker || "").toLowerCase().includes(searchLower) && !(f.company_name || "").toLowerCase().includes(searchLower)) return false;
    return true;
  });

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <ShieldCheck className="h-6 w-6 text-primary" />
            Admin Dashboard
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Review AI Analyst feedback and push to Claude for model training.
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" size="icon" onClick={fetchFeedback} disabled={isLoading}>
            <RefreshCw className={cn("h-4 w-4", isLoading && "animate-spin")} />
          </Button>
          <Button variant="outline" className="gap-2" onClick={handleExport}>
            <Download className="h-4 w-4" />
            Export CSV
          </Button>
        </div>
      </div>

      {errorMsg && (
        <div className="bg-destructive/10 text-destructive border border-destructive/20 rounded-xl p-4 flex items-center gap-3">
          <AlertTriangle className="h-5 w-5 flex-shrink-0" />
          <p className="text-sm font-medium">{errorMsg}</p>
        </div>
      )}

      {/* Stats */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="glass-card rounded-xl p-5 border-l-4 border-l-yellow-500">
          <p className="text-sm text-muted-foreground font-medium uppercase tracking-wider mb-1">Pending</p>
          <div className="flex items-center gap-3">
            <Clock className="h-8 w-8 text-yellow-500 opacity-50" />
            <h3 className="text-3xl font-bold text-yellow-500">{pendingCount}</h3>
          </div>
        </div>
        <div className="glass-card rounded-xl p-5 border-l-4 border-l-green-500">
          <p className="text-sm text-muted-foreground font-medium uppercase tracking-wider mb-1">Approved</p>
          <div className="flex items-center gap-3">
            <CheckCircle2 className="h-8 w-8 text-green-500 opacity-50" />
            <h3 className="text-3xl font-bold text-green-500">{approvedCount}</h3>
          </div>
        </div>
        <div className="glass-card rounded-xl p-5 border-l-4 border-l-destructive">
          <p className="text-sm text-muted-foreground font-medium uppercase tracking-wider mb-1">Rejected</p>
          <div className="flex items-center gap-3">
            <XCircle className="h-8 w-8 text-destructive opacity-50" />
            <h3 className="text-3xl font-bold text-destructive">{rejectedCount}</h3>
          </div>
        </div>
        <div className="glass-card rounded-xl p-5">
          <p className="text-sm text-muted-foreground font-medium uppercase tracking-wider mb-1">Total</p>
          <div className="flex items-center gap-3">
            <ShieldCheck className="h-8 w-8 text-primary opacity-50" />
            <h3 className="text-3xl font-bold text-primary">{feedback.length}</h3>
          </div>
        </div>
      </div>

      <div className="grid lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-4">
          {/* Filters */}
          <div className="flex items-center gap-3">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search ticker..."
                className="pl-9 bg-secondary/50"
              />
            </div>
            <Select value={filter} onValueChange={setFilter}>
              <SelectTrigger className="w-40 bg-secondary/50">
                <SelectValue placeholder="Status" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Status</SelectItem>
                <SelectItem value="pending">Pending</SelectItem>
                <SelectItem value="approved">Approved</SelectItem>
                <SelectItem value="rejected">Rejected</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {/* Feedback List */}
          <div className="space-y-4">
            {isLoading ? (
              <div className="text-center p-12 glass-card rounded-xl">
                <RefreshCw className="h-8 w-8 text-primary animate-spin mx-auto mb-4" />
                <p className="text-muted-foreground font-medium">Loading feedback...</p>
              </div>
            ) : filteredFeedback.map(item => (
              <div 
                key={item.id} 
                className={cn(
                  "glass-card rounded-xl p-5 transition-all duration-200 border-l-4",
                  item.status === "pending" ? "border-l-yellow-500" :
                  item.status === "approved" ? "border-l-green-500" :
                  "border-l-destructive"
                )}
              >
                <div className="flex items-start justify-between mb-3">
                  <div>
                    <div className="flex items-center gap-3">
                      <span className="text-lg font-bold text-primary">{item.ticker}</span>
                      <span className={cn(
                        "text-xs font-bold uppercase px-2 py-1 rounded-full",
                        item.status === "pending" ? "bg-yellow-500/10 text-yellow-500" :
                        item.status === "approved" ? "bg-green-500/10 text-green-500" :
                        "bg-destructive/10 text-destructive"
                      )}>
                        {item.status}
                      </span>
                    </div>
                    <p className="text-sm font-semibold">{item.company_name}</p>
                    <p className="text-xs text-muted-foreground">{item.model_name} · {new Date(item.submitted_at).toLocaleDateString()}</p>
                  </div>
                </div>

                <div className="bg-secondary/30 p-3 rounded-lg mb-4 text-sm leading-relaxed">
                  {item.note}
                </div>

                <div className="flex flex-wrap gap-4 mb-4">
                  <div className="bg-secondary/50 px-3 py-2 rounded-lg text-sm">
                    <span className="text-muted-foreground text-xs block mb-1 uppercase">Model Shows</span>
                    <span className="font-semibold">{item.current_value || "N/A"}</span>
                  </div>
                  <div className="bg-primary/10 px-3 py-2 rounded-lg text-sm border border-primary/20">
                    <span className="text-primary text-xs block mb-1 uppercase font-semibold">Analyst Suggests</span>
                    <span className="font-bold text-primary">{item.suggested_value || "N/A"}</span>
                  </div>
                </div>

                {item.status === "pending" ? (
                  <div className="flex items-center gap-3 mt-4 pt-4 border-t border-border/50">
                    <Button size="sm" onClick={() => handleReview(item.id, "approved")} className="bg-green-500 hover:bg-green-600 text-white gap-1 flex-1">
                      <CheckCircle2 className="h-4 w-4" /> Approve
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => handleReview(item.id, "rejected")} className="text-destructive border-destructive/50 hover:bg-destructive/10 gap-1 flex-1">
                      <XCircle className="h-4 w-4" /> Reject
                    </Button>
                  </div>
                ) : (
                  <div className="text-xs text-muted-foreground italic mt-4 pt-4 border-t border-border/50">
                    {item.reviewer_note ? `Reviewer note: ${item.reviewer_note}` : "Reviewed successfully."}
                  </div>
                )}
              </div>
            ))}

            {!isLoading && filteredFeedback.length === 0 && (
              <div className="text-center p-12 glass-card rounded-xl">
                <ShieldCheck className="h-12 w-12 text-muted-foreground opacity-50 mx-auto mb-4" />
                <p className="text-muted-foreground font-medium">No feedback items found for this filter.</p>
              </div>
            )}
          </div>
        </div>

        {/* Generate Prompt Panel */}
        <div className="space-y-4">
          <div className="glass-card rounded-xl p-6 bg-gradient-to-br from-primary/10 to-transparent border-primary/20 sticky top-6">
            <h3 className="text-lg font-bold flex items-center gap-2 mb-2">
              <Send className="h-5 w-5 text-primary" />
              Train Claude Model
            </h3>
            <p className="text-sm text-muted-foreground mb-6">
              Push all approved feedback to Claude to automatically update and refine the `equity_analyst.py` valuation models.
            </p>
            
            <Button 
              onClick={handleGeneratePrompt}
              disabled={isGenerating || approvedCount === 0}
              className="w-full bg-primary font-semibold shadow-lg shadow-primary/20 mb-4"
            >
              {isGenerating ? (
                <span className="flex items-center gap-2"><RefreshCw className="h-4 w-4 animate-spin" /> Generating...</span>
              ) : (
                <span className="flex items-center gap-2"><Send className="h-4 w-4" /> Generate Claude Prompt</span>
              )}
            </Button>

            {claudePrompt && (
              <div className="mt-4">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs font-semibold text-primary uppercase">Prompt Ready</span>
                  <Button variant="ghost" size="sm" className="h-6 text-xs px-2" onClick={() => navigator.clipboard.writeText(claudePrompt)}>Copy</Button>
                </div>
                <textarea 
                  className="w-full h-[300px] bg-[var(--input)] text-foreground rounded-lg p-3 text-xs font-mono border border-[var(--border)] focus:outline-none resize-none"
                  value={claudePrompt}
                  readOnly
                />
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
