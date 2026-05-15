'use client';

// ============================================================
// Report Analyser — ERA RAG
// Two tabs: Chat (Q&A over indexed docs) + Documents (upload)
// All data from era_docs.duckdb via ERA server (port 5050)
// No Supabase dependency.
// ============================================================
import { useState, useEffect } from 'react';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Input }  from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Search, MessageSquare, FileText, RefreshCw, TrendingUp } from 'lucide-react';
import { ChatTab }          from '@/components/promise-tracker/tabs/ChatTab';
import { EraDocumentsTab }  from '@/components/promise-tracker/tabs/EraDocumentsTab';
import { PromiseScoreTab }  from '@/components/promise-tracker/tabs/PromiseScoreTab';

const QUICK_COMPANIES = ['TCS', 'INFY', 'RELIANCE', 'HDFCBANK', 'ITC', 'WIPRO', 'ADANIENT', 'TATAMOTORS'];

export default function ReportAnalyserPage() {
  const [symbol,       setSymbol]       = useState('');
  const [inputSymbol,  setInputSymbol]  = useState('');
  const [activeTab,    setActiveTab]    = useState('score');
  // Triggers ChatTab to re-check ERA doc status after a new upload
  const [docVersion,   setDocVersion]   = useState(0);
  // Bumped each time Analyse is clicked — causes PromiseScoreTab to re-fetch
  const [scoreTrigger, setScoreTrigger] = useState(0);

  // ── Auto-load from ?symbol= or ?ticker= URL param ─────────
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const sym = params.get('symbol') || params.get('ticker');
    if (sym) {
      const upper = sym.trim().toUpperCase();
      setInputSymbol(upper);
      setSymbol(upper);
    }
  }, []);

  const handleSearch = () => {
    const sym = inputSymbol.trim().toUpperCase();
    if (!sym) return;
    setSymbol(sym);
    setActiveTab('score');
    setScoreTrigger(v => v + 1);
  };

  const handleDocsChanged = () => {
    // Bump version so ChatTab re-queries ERA doc status
    setDocVersion(v => v + 1);
  };

  return (
    <div className="min-h-screen bg-[#f5f6f8] text-[#1a1f36]">

      {/* ── Header ── */}
      <div className="border-b border-[#e1e4e8] bg-white shadow-sm">
        <div className="mx-auto max-w-5xl px-4 py-4">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-purple-600">
                <FileText className="h-5 w-5 text-white" />
              </div>
              <div>
                <h1 className="text-xl font-bold tracking-tight">Promise vs Delivery Tracker</h1>
                <p className="text-xs text-gray-400">Management credibility &amp; governance analysis</p>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
                <Input
                  value={inputSymbol}
                  onChange={e => setInputSymbol(e.target.value.toUpperCase())}
                  onKeyDown={e => e.key === 'Enter' && handleSearch()}
                  placeholder="Enter NSE symbol…"
                  className="w-48 bg-white border-[#e1e4e8] pl-9 text-[#1a1f36] placeholder:text-[#9ca3af]"
                />
              </div>
              <Button
                onClick={handleSearch}
                className="bg-indigo-600 hover:bg-indigo-700"
              >
                <RefreshCw className="mr-1 h-4 w-4" />
                Analyse
              </Button>
            </div>
          </div>

          {/* Quick-pick chips */}
          <div className="mt-3 flex flex-wrap gap-2">
            {QUICK_COMPANIES.map(co => (
              <button
                key={co}
                onClick={() => { setInputSymbol(co); setSymbol(co); setActiveTab('score'); setScoreTrigger(v => v + 1); }}
                className={`rounded-full border px-3 py-1 text-xs transition-colors ${
                  symbol === co
                    ? 'border-indigo-400 bg-indigo-50 text-indigo-700 font-medium'
                    : 'border-[#e1e4e8] bg-white text-[#6e7891] hover:border-indigo-400 hover:text-indigo-600'
                }`}
              >
                {co}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* ── Main content ── */}
      <div className="mx-auto max-w-5xl px-4 py-6">

        {/* Landing state */}
        {!symbol && (
          <div className="flex flex-col items-center justify-center py-24 text-center">
            <div className="mb-4 flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-purple-600 shadow-lg">
              <MessageSquare className="h-8 w-8 text-white" />
            </div>
            <h3 className="mb-1 text-lg font-semibold text-[#1a1f36]">
              Document Q&amp;A — Annual Reports, Con-calls &amp; More
            </h3>
            <p className="mb-6 max-w-md text-sm text-[#6e7891]">
              Enter any NSE symbol to ask questions grounded strictly in indexed filings.
              Upload your own PDFs, audio, or video transcripts too.
            </p>
            <div className="flex flex-wrap justify-center gap-2">
              {QUICK_COMPANIES.map(co => (
                <button
                  key={co}
                  onClick={() => { setInputSymbol(co); setSymbol(co); setActiveTab('score'); setScoreTrigger(v => v + 1); }}
                  className="rounded-lg border border-[#e1e4e8] bg-white px-4 py-2 text-sm font-medium text-[#6e7891] hover:border-indigo-400 hover:text-indigo-600 shadow-sm transition"
                >
                  {co}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Tabs — only when a symbol is active */}
        {symbol && (
          <Tabs value={activeTab} onValueChange={setActiveTab} className="space-y-4">
            <TabsList className="grid w-full grid-cols-3 bg-white border border-[#e1e4e8] shadow-sm">
              <TabsTrigger
                value="score"
                className="data-[state=active]:bg-indigo-600 data-[state=active]:text-white text-[#6e7891]"
              >
                <TrendingUp className="mr-1.5 h-4 w-4" />
                Score
              </TabsTrigger>
              <TabsTrigger
                value="chat"
                className="data-[state=active]:bg-indigo-600 data-[state=active]:text-white text-[#6e7891]"
              >
                <MessageSquare className="mr-1.5 h-4 w-4" />
                Chat
              </TabsTrigger>
              <TabsTrigger
                value="documents"
                className="data-[state=active]:bg-indigo-600 data-[state=active]:text-white text-[#6e7891]"
              >
                <FileText className="mr-1.5 h-4 w-4" />
                Documents
              </TabsTrigger>
            </TabsList>

            <TabsContent value="score">
              <PromiseScoreTab
                key={`${symbol}-${scoreTrigger}`}
                symbol={symbol}
                triggerKey={scoreTrigger}
              />
            </TabsContent>

            <TabsContent value="chat">
              {/* key={docVersion} forces ChatTab to re-run the ERA status check after uploads */}
              <ChatTab
                key={`${symbol}-${docVersion}`}
                symbol={symbol}
              />
            </TabsContent>

            <TabsContent value="documents">
              <EraDocumentsTab
                symbol={symbol}
                onDocsChange={handleDocsChanged}
              />
            </TabsContent>
          </Tabs>
        )}
      </div>
    </div>
  );
}
