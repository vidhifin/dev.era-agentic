"use client";

import { useState, useEffect } from "react";
import { 
  Newspaper, 
  ExternalLink, 
  Clock, 
  TrendingUp, 
  TrendingDown, 
  Minus,
  Globe,
  MapPin,
  RefreshCw,
  AlertCircle
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { NewsDetailModal } from "@/components/news-detail-modal";

const API = "";

interface NewsItem {
  headline: string;
  theme: string;
  impact: "positive" | "negative" | "neutral";
  timeframe: string;
  insight: string;
  url: string;
  pub_date: string;
  source: string;
  url_hash?: string;
  image_url?: string;
}

interface NewsData {
  items: NewsItem[];
  error?: string;
}

interface SectorBlock {
  sector: string;
  icon: string;
  impact: string;
  summary: string;
  items: NewsItem[];
  count: number;
}

export function NewsView() {
  const [marketNews, setMarketNews] = useState<NewsData>({ items: [] });
  const [globalNews, setGlobalNews] = useState<NewsData>({ items: [] });
  const [stockNews, setStockNews] = useState<NewsData>({ items: [] });
  const [stockBlocks, setStockBlocks] = useState<{ ticker: string; items: NewsItem[] }[]>([]);
  const [sectorNews, setSectorNews] = useState<SectorBlock[]>([]);
  const [loadingStocks, setLoadingStocks] = useState(true);
  const [loading, setLoading] = useState<"market" | "global" | "both" | "none">("both");
  const [activeTab, setActiveTab] = useState("stocks");
  // News detail overlay: the list being browsed + the open index.
  const [detail, setDetail] = useState<{ items: NewsItem[]; index: number } | null>(null);
  const openDetail = (items: NewsItem[], index: number) => setDetail({ items, index });

  const fetchStockNews = async (force = false) => {
    setLoadingStocks(true);
    try {
      const [myRes, secRes] = await Promise.all([
        fetch(`${API}/api/my-stock-news${force ? "?force=1" : ""}`),
        fetch(`${API}/api/sector-news${force ? "?force=1" : ""}`),
      ]);
      const myData = await myRes.json();
      const items = Array.isArray(myData.flat_news) ? myData.flat_news : [];
      setStockNews({ items, error: items.length ? undefined : myData.error });
      // Group per ticker (mirror sector blocks) so both columns share one card rhythm.
      const order: string[] = Array.isArray(myData.tickers) ? myData.tickers.map((t: any) => t.ticker) : [];
      const byTicker = myData.news || {};
      const blocks = order
        .map((sym) => ({ ticker: sym, items: (byTicker[sym] || []).slice(0, 4) }))
        .filter((b) => b.items.length);
      setStockBlocks(blocks);
      const secData = await secRes.json();
      setSectorNews(Array.isArray(secData.sectors) ? secData.sectors : []);
    } catch {
      setStockNews({ items: [], error: "Failed to connect to the backend." });
      setStockBlocks([]);
      setSectorNews([]);
    } finally {
      setLoadingStocks(false);
    }
  };

  const fetchNews = async (type: "market" | "global", force = false) => {
    setLoading(prev => prev === "both" ? "both" : type);
    try {
      const endpoint = type === "market" ? "/api/market-news" : "/api/global-news";
      const res = await fetch(`${API}${endpoint}${force ? '?force=1' : ''}`);
      const data = await res.json();
      
      if (type === "market") {
        setMarketNews(data);
      } else {
        setGlobalNews(data);
      }
    } catch (e: any) {
      console.error(e);
      if (type === "market") {
        setMarketNews({ items: [], error: "Failed to connect to the backend." });
      } else {
        setGlobalNews({ items: [], error: "Failed to connect to the backend." });
      }
    } finally {
      setLoading(prev => prev === "both" ? (type === "market" ? "global" : "market") : "none");
    }
  };

  useEffect(() => {
    fetchNews("market");
    fetchNews("global");
    fetchStockNews();
  }, []);

  const formatDate = (dateStr: string) => {
    if (!dateStr) return "Recent";
    try {
      const d = new Date(dateStr);
      if (isNaN(d.getTime())) return dateStr;
      
      // Simple relative time formatting
      const now = new Date();
      const diffMs = now.getTime() - d.getTime();
      const diffHours = Math.floor(diffMs / (1000 * 60 * 60));
      
      if (diffHours < 24) {
        if (diffHours === 0) return "Just now";
        return `${diffHours}h ago`;
      }
      
      return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
    } catch {
      return dateStr;
    }
  };

  const getImpactColor = (impact: string) => {
    switch (impact.toLowerCase()) {
      case "positive": return "text-green-500 bg-green-500/10 border-green-500/20";
      case "negative": return "text-red-500 bg-red-500/10 border-red-500/20";
      default: return "text-gray-400 bg-gray-500/10 border-gray-500/20";
    }
  };

  const getImpactIcon = (impact: string) => {
    switch (impact.toLowerCase()) {
      case "positive": return <TrendingUp className="h-3 w-3 mr-1" />;
      case "negative": return <TrendingDown className="h-3 w-3 mr-1" />;
      default: return <Minus className="h-3 w-3 mr-1" />;
    }
  };

  const renderNewsCards = (newsData: NewsData, isLoading: boolean, type: "market" | "global") => {
    if (isLoading) {
      return (
        <div className="grid gap-4 md:grid-cols-2">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="glass-card rounded-xl p-5 animate-pulse flex flex-col h-full space-y-4">
              <div className="flex justify-between items-start">
                <div className="h-4 bg-muted/50 rounded w-1/4"></div>
                <div className="h-4 bg-muted/50 rounded w-1/6"></div>
              </div>
              <div className="h-6 bg-muted/50 rounded w-3/4"></div>
              <div className="h-16 bg-muted/50 rounded w-full flex-grow"></div>
              <div className="flex justify-between items-center pt-4 border-t border-border/30">
                <div className="h-3 bg-muted/50 rounded w-1/3"></div>
                <div className="h-3 bg-muted/50 rounded w-1/4"></div>
              </div>
            </div>
          ))}
        </div>
      );
    }

    if (newsData.error) {
      return (
        <div className="glass-card rounded-xl p-8 flex flex-col items-center justify-center text-center">
          <AlertCircle className="h-12 w-12 text-destructive mb-4 opacity-80" />
          <h3 className="text-lg font-semibold text-foreground mb-2">Failed to load news</h3>
          <p className="text-muted-foreground mb-6 max-w-md">{newsData.error}</p>
          <Button onClick={() => fetchNews(type, true)} variant="outline">
            <RefreshCw className="mr-2 h-4 w-4" /> Try Again
          </Button>
        </div>
      );
    }

    if (!newsData.items || newsData.items.length === 0) {
      return (
        <div className="glass-card rounded-xl p-8 text-center">
          <p className="text-muted-foreground">No news articles found right now.</p>
        </div>
      );
    }

    return (
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {newsData.items.map((item, i) => (
          <button
            key={i}
            type="button"
            onClick={() => openDetail(newsData.items, i)}
            className="glass-card rounded-xl p-5 flex flex-col h-full text-left transition-all duration-300 hover:border-primary/50 hover:bg-secondary/40 hover:-translate-y-1 cursor-pointer"
            style={{ animationDelay: `${i * 100}ms` }}
          >
            <div className="flex justify-between items-start mb-3">
              <Badge variant="outline" className="bg-background/50 text-[10px] font-medium tracking-wider">
                {item.theme || "General"}
              </Badge>
              <Badge variant="outline" className={cn("text-xs font-semibold px-2 py-1 flex items-center border shadow-sm", getImpactColor(item.impact))}>
                {getImpactIcon(item.impact)}
                <span className="capitalize">Sentiment: {item.impact}</span>
              </Badge>
            </div>
            
            <h3 className="text-base font-semibold leading-snug mb-3 text-foreground/90 line-clamp-2">
              {item.headline}
            </h3>
            
            <p className="text-sm text-muted-foreground leading-relaxed flex-grow line-clamp-3 mb-4">
              {item.insight}
            </p>
            
            <div className="flex items-center justify-between pt-4 border-t border-border/40 mt-auto text-xs text-muted-foreground">
              <div className="flex items-center gap-3">
                <span className="flex items-center font-medium text-foreground/60">
                  {item.source || "Market News"}
                </span>
                <span className="flex items-center gap-1 opacity-70">
                  <Clock className="h-3 w-3" />
                  {formatDate(item.pub_date)}
                </span>
              </div>
              
              <span className="flex items-center gap-1 text-primary opacity-80">
                Read more <ExternalLink className="h-3 w-3" />
              </span>
            </div>
          </button>
        ))}
      </div>
    );
  };

  const dotColor = (impact: string) =>
    impact === "positive" ? "bg-green-500" : impact === "negative" ? "bg-red-500" : "bg-gray-400";

  const compactNewsRow = (it: NewsItem, i: number, list: NewsItem[], accent = "border-green-500/50") => (
    <button
      key={i}
      type="button"
      onClick={() => openDetail(list, i)}
      className={cn("block w-full text-left rounded-lg border-l-2 bg-background/40 px-3 py-2 transition-colors hover:bg-secondary/50 cursor-pointer", accent)}
    >
      <div className="flex items-center gap-2 text-[11px] text-muted-foreground mb-0.5">
        <span className={cn("h-1.5 w-1.5 rounded-full", dotColor(it.impact))} />
        <span className="font-medium text-foreground/60">{(it as any).ticker || it.source || "News"}</span>
        <span>·</span>
        <span>{formatDate(it.pub_date)}</span>
        <ExternalLink className="h-3 w-3 ml-auto opacity-60" />
      </div>
      <p className="text-sm font-medium leading-snug line-clamp-2">{it.headline}</p>
      {it.insight && <p className="text-xs text-muted-foreground mt-1 line-clamp-2">{it.insight}</p>}
    </button>
  );

  const renderSectorBlock = (b: SectorBlock) => (
    <div key={b.sector} className="glass-card rounded-xl p-4 space-y-3">
      <div className="flex items-center gap-2">
        <span className="text-lg leading-none">{b.icon}</span>
        <span className="font-semibold text-sm">{b.sector}</span>
        <span className={cn("ml-auto h-2.5 w-2.5 rounded-full", dotColor(b.impact))} title={`Sentiment: ${b.impact}`} />
      </div>
      {b.summary && (
        <div className="rounded-lg border-l-2 border-primary/60 bg-secondary/30 px-3 py-2 text-xs text-muted-foreground leading-relaxed">
          {b.summary}
        </div>
      )}
      <div className="space-y-2">{b.items.map((it, i) => compactNewsRow(it, i, b.items))}</div>
    </div>
  );

  const renderTickerBlock = (b: { ticker: string; items: NewsItem[] }) => (
    <div key={b.ticker} className="glass-card rounded-xl p-4 space-y-3">
      <div className="flex items-center gap-2">
        <span className="flex h-6 items-center rounded-md bg-primary/15 px-2 text-xs font-bold text-primary">{b.ticker}</span>
        <span className="text-xs text-muted-foreground">{b.items.length} update{b.items.length > 1 ? "s" : ""}</span>
      </div>
      <div className="space-y-2">{b.items.map((it, i) => compactNewsRow(it, i, b.items, "border-primary/50"))}</div>
    </div>
  );

  const renderStocksAndSectors = () => {
    if (loadingStocks) {
      return (
        <div className="grid gap-6 lg:grid-cols-2">
          {[0, 1].map((c) => (
            <div key={c} className="space-y-3">
              {[1, 2, 3].map((i) => (
                <div key={i} className="glass-card rounded-xl p-4 h-32 animate-pulse" />
              ))}
            </div>
          ))}
        </div>
      );
    }
    return (
      <div className="grid gap-6 lg:grid-cols-2">
        {/* Your Stocks */}
        <div className="space-y-3">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground flex items-center gap-2">
            <TrendingUp className="h-4 w-4" /> Your Stocks
          </h3>
          {stockBlocks.length === 0 ? (
            <div className="glass-card rounded-xl p-6 text-sm text-muted-foreground text-center">
              No stock views yet — browse some stocks in the Markets tab first.
            </div>
          ) : (
            <div className="space-y-4">{stockBlocks.map(renderTickerBlock)}</div>
          )}
        </div>
        {/* Sector Pulse */}
        <div className="space-y-3">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground flex items-center gap-2">
            <Globe className="h-4 w-4" /> Sector Pulse
          </h3>
          {sectorNews.length === 0 ? (
            <div className="glass-card rounded-xl p-6 text-sm text-muted-foreground text-center">
              Sector news is being gathered — check back shortly.
            </div>
          ) : (
            <div className="space-y-4">{sectorNews.map(renderSectorBlock)}</div>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Newspaper className="h-6 w-6 text-primary" />
            Live Market News
          </h1>
          <p className="text-muted-foreground mt-1">
            Real-time insights synthesized by AI
          </p>
        </div>
        
        <Button 
          variant="outline" 
          size="sm" 
          onClick={() => activeTab === "stocks" ? fetchStockNews(true) : fetchNews(activeTab as "market" | "global", true)}
          disabled={loading !== "none" || loadingStocks}
          className="w-fit"
        >
          <RefreshCw className={cn("mr-2 h-4 w-4", loading !== "none" ? "animate-spin" : "")} />
          Refresh
        </Button>
      </div>

      <Tabs defaultValue="stocks" value={activeTab} onValueChange={setActiveTab} className="w-full">
        <TabsList className="mb-6 w-full grid grid-cols-3">
          <TabsTrigger value="market" className="flex items-center gap-2">
            <MapPin className="h-4 w-4" />
            Indian Market
          </TabsTrigger>
          <TabsTrigger value="global" className="flex items-center gap-2">
            <Globe className="h-4 w-4" />
            Global Macro
          </TabsTrigger>
          <TabsTrigger value="stocks" className="flex items-center gap-2">
            <TrendingUp className="h-4 w-4" />
            Stocks &amp; Sectors
          </TabsTrigger>
        </TabsList>

        <TabsContent value="market" className="mt-0 outline-none">
          {renderNewsCards(marketNews, loading === "market" || loading === "both", "market")}
        </TabsContent>

        <TabsContent value="global" className="mt-0 outline-none">
          {renderNewsCards(globalNews, loading === "global" || loading === "both", "global")}
        </TabsContent>

        <TabsContent value="stocks" className="mt-0 outline-none">
          {renderStocksAndSectors()}
        </TabsContent>
      </Tabs>

      {detail && (
        <NewsDetailModal
          items={detail.items}
          index={detail.index}
          onClose={() => setDetail(null)}
          onIndex={(i) => setDetail((d) => (d ? { ...d, index: i } : d))}
        />
      )}
    </div>
  );
}
