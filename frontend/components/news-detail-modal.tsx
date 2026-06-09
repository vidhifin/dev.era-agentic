"use client";

import { useEffect, useState, useCallback } from "react";
import { X, ChevronLeft, ChevronRight, ExternalLink, Clock, TrendingUp, TrendingDown, Minus, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { Markdown } from "@/components/markdown";

export interface NewsLite {
  url_hash?: string;
  headline: string;
  theme?: string;
  impact?: string;
  insight?: string;
  url?: string;
  pub_date?: string;
  source?: string;
  image_url?: string;
}

interface Detail extends NewsLite {
  long_summary?: string;
  summary?: string;
  tags?: string[];
}

const impactStyle = (i = "neutral") =>
  i === "positive" ? "text-green-500 bg-green-500/10 border-green-500/20"
    : i === "negative" ? "text-red-500 bg-red-500/10 border-red-500/20"
      : "text-gray-400 bg-gray-500/10 border-gray-500/20";

const ImpactIcon = ({ i }: { i?: string }) =>
  i === "positive" ? <TrendingUp className="h-3.5 w-3.5" /> : i === "negative" ? <TrendingDown className="h-3.5 w-3.5" /> : <Minus className="h-3.5 w-3.5" />;

export function NewsDetailModal({
  items, index, onClose, onIndex,
}: {
  items: NewsLite[];
  index: number;
  onClose: () => void;
  onIndex: (i: number) => void;
}) {
  const item = items[index];
  const [detail, setDetail] = useState<Detail | null>(null);
  const [loading, setLoading] = useState(true);

  const go = useCallback((d: number) => {
    const n = index + d;
    if (n >= 0 && n < items.length) onIndex(n);
  }, [index, items.length, onIndex]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setDetail(null);
    const hash = item?.url_hash;
    if (!hash) {
      // No hash → just show what we have (no long summary).
      setDetail({ ...item, long_summary: "" });
      setLoading(false);
      return;
    }
    fetch(`/api/news/detail/${encodeURIComponent(hash)}`)
      .then((r) => r.json())
      .then((d) => { if (alive) setDetail(d?.error ? { ...item } : d); })
      .catch(() => { if (alive) setDetail({ ...item }); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [item?.url_hash]); // eslint-disable-line react-hooks/exhaustive-deps

  // Keyboard nav
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowRight") go(1);
      else if (e.key === "ArrowLeft") go(-1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, onClose]);

  if (!item) return null;
  const d = detail || item;

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 backdrop-blur-sm p-4 overflow-y-auto" onClick={onClose}>
      <div
        className="glass-card relative my-8 w-full max-w-3xl rounded-2xl border border-border/60 bg-card shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top bar */}
        <div className="sticky top-0 z-10 flex items-center justify-between gap-2 border-b border-border/50 bg-card/95 backdrop-blur px-5 py-3 rounded-t-2xl">
          <span className="text-xs text-muted-foreground">{index + 1} of {items.length}</span>
          <div className="flex items-center gap-1.5">
            <button onClick={() => go(-1)} disabled={index === 0} className="rounded-lg border border-border/60 p-1.5 hover:bg-muted/50 disabled:opacity-30" title="Previous (←)"><ChevronLeft className="h-4 w-4" /></button>
            <button onClick={() => go(1)} disabled={index === items.length - 1} className="rounded-lg border border-border/60 p-1.5 hover:bg-muted/50 disabled:opacity-30" title="Next (→)"><ChevronRight className="h-4 w-4" /></button>
            <button onClick={onClose} className="rounded-lg border border-border/60 p-1.5 hover:bg-muted/50 ml-1" title="Close (Esc)"><X className="h-4 w-4" /></button>
          </div>
        </div>

        <div className="p-5 sm:p-7 space-y-5">
          {/* Image */}
          {d.image_url ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={d.image_url} alt="" className="w-full max-h-64 object-cover rounded-xl border border-border/40" onError={(e) => { (e.target as HTMLImageElement).style.display = "none"; }} />
          ) : null}

          {/* Meta row */}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {d.theme && <span className="rounded-full border border-border/60 px-2.5 py-1 uppercase tracking-wider text-muted-foreground">{d.theme}</span>}
            <span className={cn("flex items-center gap-1 rounded-full border px-2.5 py-1 font-semibold capitalize", impactStyle(d.impact))}>
              <ImpactIcon i={d.impact} /> {d.impact || "neutral"}
            </span>
            {d.pub_date && <span className="flex items-center gap-1 text-muted-foreground"><Clock className="h-3.5 w-3.5" /> {d.pub_date}</span>}
            {d.source && <span className="text-muted-foreground">· {d.source}</span>}
          </div>

          <h1 className="text-xl sm:text-2xl font-bold leading-snug">{d.headline}</h1>

          {(d as Detail).insight && (
            <p className="text-sm text-muted-foreground border-l-2 border-primary/50 pl-3">{(d as Detail).insight}</p>
          )}

          {/* Long-form analysis */}
          {loading ? (
            <div className="flex items-center gap-2 text-muted-foreground py-10 justify-center">
              <Loader2 className="h-5 w-5 animate-spin" /> Generating detailed analysis…
            </div>
          ) : (d as Detail).long_summary ? (
            <Markdown>{(d as Detail).long_summary as string}</Markdown>
          ) : (
            <p className="text-sm text-muted-foreground">{(d as Detail).summary || d.insight || "No further detail available."}</p>
          )}

          {/* Source link */}
          {d.url && (
            <a href={d.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 text-sm text-primary hover:underline">
              Read the original at {d.source || "source"} <ExternalLink className="h-3.5 w-3.5" />
            </a>
          )}
        </div>
      </div>
    </div>
  );
}
