"use client";

import { AppSidebar } from "@/components/app-sidebar";
import { MacroTicker } from "@/components/macro-ticker";
import { StockHeader } from "@/components/stock-header";
import { MetricsCard } from "@/components/metrics-card";
import { StockChart } from "@/components/stock-chart";
import { FinancialTable } from "@/components/financial-table";
import { AgentChatBox } from "@/components/agent-chat-box";
import { SectorBenchmarks } from "@/components/sector-benchmarks";
import { FAQSection } from "@/components/faq-section";
import { useStockData } from "@/hooks/useStockData";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Wallet,
  TrendingUp,
  PiggyBank,
  CircleDollarSign,
  Percent,
  Scale,
} from "lucide-react";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";

function DashboardContent() {
  const searchParams = useSearchParams();
  const ticker = searchParams.get("ticker") || "RELIANCE";
  const { stockData, priceHistory, financialData, isLoading, error } = useStockData(ticker);

  if (isLoading) return <div className="min-h-screen bg-background flex items-center justify-center">Loading Dashboard...</div>;
  if (error) return <div className="min-h-screen bg-background flex items-center justify-center text-destructive">Error loading data: {error}</div>;

  return (
    <div className="min-h-screen bg-background">
      <AppSidebar />
      
      <main className="pl-16 lg:pl-64">
        {/* Macro Ticker */}
        <MacroTicker />
        
        <div className="p-4 lg:p-6 space-y-6">
          {/* Stock Header */}
          <StockHeader
            ticker={stockData.ticker}
            name={stockData.name}
            sector={stockData.sector}
            price={stockData.price}
            change={stockData.change}
            changePercent={stockData.changePercent}
            volume={stockData.volume}
            dayHigh={stockData.dayHigh}
            dayLow={stockData.dayLow}
          />

          {/* Key Metrics Grid */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
            <MetricsCard
              title="Market Cap"
              value={stockData.marketCap || "N/A"}
              subtitle="Large Cap"
              icon={<Wallet className="h-4 w-4" />}
              tooltip="Total market value of outstanding shares"
              delay={0}
            />
            <MetricsCard
              title="P/E Ratio"
              value={stockData.pe || "N/A"}
              subtitle="TTM Basis"
              trend={2.4}
              icon={<TrendingUp className="h-4 w-4" />}
              tooltip="Price to Earnings ratio (Trailing Twelve Months)"
              delay={1}
            />
            <MetricsCard
              title="ROE"
              value={stockData.roe != null ? `${stockData.roe}%` : "N/A"}
              subtitle="Return on Equity"
              trend={-0.8}
              icon={<Percent className="h-4 w-4" />}
              tooltip="Net income divided by shareholders' equity"
              delay={2}
            />
            <MetricsCard
              title="Book Value"
              value={stockData.bookValue != null ? `₹${stockData.bookValue.toLocaleString("en-IN")}` : "N/A"}
              subtitle="Per Share"
              icon={<PiggyBank className="h-4 w-4" />}
              tooltip="Net asset value per share"
              delay={3}
            />
            <MetricsCard
              title="Debt/Equity"
              value={stockData.debtToEquity || "N/A"}
              subtitle="Leverage Ratio"
              trend={-5.2}
              icon={<Scale className="h-4 w-4" />}
              tooltip="Total debt divided by total equity"
              delay={4}
            />
            <MetricsCard
              title="Cash"
              value={stockData.cashEquivalents || "N/A"}
              subtitle="Cash & Equivalents"
              icon={<CircleDollarSign className="h-4 w-4" />}
              tooltip="Liquid assets on balance sheet"
              delay={4}
            />
          </div>

          {/* Tabs for different views */}
          <Tabs defaultValue="overview" className="w-full">
            <TabsList className="glass-card h-auto p-1 flex-wrap">
              <TabsTrigger 
                value="overview" 
                className="data-[state=active]:bg-primary/20 data-[state=active]:text-primary"
              >
                Overview
              </TabsTrigger>
              <TabsTrigger 
                value="financials"
                className="data-[state=active]:bg-primary/20 data-[state=active]:text-primary"
              >
                Financials
              </TabsTrigger>
              <TabsTrigger 
                value="ai-research"
                className="data-[state=active]:bg-accent/20 data-[state=active]:text-accent"
              >
                AI Research
              </TabsTrigger>
              <TabsTrigger 
                value="sector"
                className="data-[state=active]:bg-primary/20 data-[state=active]:text-primary"
              >
                Sector Analysis
              </TabsTrigger>
            </TabsList>

            <TabsContent value="overview" className="mt-6 space-y-6">
              <StockChart data={priceHistory} />
              <FinancialTable data={financialData} />
            </TabsContent>

            <TabsContent value="financials" className="mt-6">
              <FinancialTable data={financialData} />
            </TabsContent>

            <TabsContent value="ai-research" className="mt-6">
              <AgentChatBox />
            </TabsContent>

            <TabsContent value="sector" className="mt-6">
              <SectorBenchmarks />
            </TabsContent>
          </Tabs>
          
          {/* FAQ Section */}
          <FAQSection />
        </div>
      </main>
    </div>
  );
}

export default function DashboardPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-background flex items-center justify-center">Loading...</div>}>
      <DashboardContent />
    </Suspense>
  );
}
