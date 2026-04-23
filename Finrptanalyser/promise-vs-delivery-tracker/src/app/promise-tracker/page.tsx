'use client';

// ============================================================
// Promise vs Delivery Tracker — Main Page
// Tabs: Chat | Dashboard | Timeline | Red Flags | Documents
// ============================================================
import { useState, useEffect, useCallback } from 'react';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import {
  Search, MessageSquare, LayoutDashboard, GitBranch,
  AlertTriangle, FileText, Download, RefreshCw, TrendingUp, Star
} from 'lucide-react';
import { ChatTab }       from '@/components/promise-tracker/tabs/ChatTab';
import { DashboardTab }  from '@/components/promise-tracker/tabs/DashboardTab';
import { TimelineTab }   from '@/components/promise-tracker/tabs/TimelineTab';
import { RedFlagsTab }   from '@/components/promise-tracker/tabs/RedFlagsTab';
import { DocumentsTab }  from '@/components/promise-tracker/tabs/DocumentsTab';
import type { CompanyDashboard, Insight } from '@/lib/promise-tracker/types';

// ── Grade colour helpers ──────────────────────────────────────
const gradeColour: Record<string, string> = {
  'A+': 'bg-emerald-500', 'A': 'bg-green-500',
  'B+': 'bg-lime-500',    'B': 'bg-yellow-500',
  'C':  'bg-orange-500',  'D': 'bg-red-400', 'F': 'bg-red-700',
};

const trendIcon = (trend?: string) => {
  if (trend === 'improving')    return <span className="text-emerald-500">▲</span>;
  if (trend === 'deteriorating') return <span className="text-red-500">▼</span>;
  return <span className="text-yellow-500">─</span>;
};

// ── Top company suggestions ───────────────────────────────────
const QUICK_COMPANIES = ['ITC', 'RELIANCE', 'HDFCBANK', 'TCS', 'INFY', 'WIPRO', 'ADANIENT', 'TATAMOTORS'];

export default function PromiseTrackerPage() {
  const [symbol, setSymbol]         = useState('');
  const [inputSymbol, setInputSymbol] = useState('');
  const [activeTab, setActiveTab]   = useState('chat');
  const [dashboard, setDashboard]   = useState<CompanyDashboard | null>(null);
  const [insights, setInsights]     = useState<Insight[]>([]);
  const [loading, setLoading]       = useState(false);
  const [error, setError]           = useState<string | null>(null);
  const [exportLoading, setExportLoading] = useState(false);

  const loadDashboard = useCallback(async (sym: string) => {
    if (!sym) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`/api/promise-tracker/dashboard?symbol=${sym.toUpperCase()}`);
      if (!res.ok) throw new Error(`Failed to load dashboard for ${sym}`);
      const json = await res.json();
      setDashboard(json.dashboard);
      setInsights(json.insights ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load');
    } finally {
      setLoading(false);
    }
  }, []);

  const handleSearch = () => {
    const sym = inputSymbol.trim().toUpperCase();
    if (!sym) return;
    setSymbol(sym);
    loadDashboard(sym);
  };

  const handleExport = async () => {
    if (!symbol) return;
    setExportLoading(true);
    try {
      const res  = await fetch(`/api/promise-tracker/export?symbol=${symbol}`);
      const data = await res.json();

      // Dynamically import jsPDF only on client
      const { jsPDF } = await import('jspdf');
      const autoTable  = (await import('jspdf-autotable')).default;

      const doc  = new jsPDF({ orientation: 'portrait', format: 'a4' });
      const pageW = doc.internal.pageSize.getWidth();

      // Cover header
      doc.setFillColor(17, 24, 39);
      doc.rect(0, 0, pageW, 42, 'F');
      doc.setTextColor(255, 255, 255);
      doc.setFontSize(20);
      doc.text('Promise vs Delivery Report', 14, 20);
      doc.setFontSize(12);
      doc.text(`${data.company.name} (${data.company.symbol}:${data.company.exchange})`, 14, 30);
      doc.setFontSize(9);
      doc.text(`Generated: ${new Date(data.generated_at).toLocaleDateString('en-IN')}`, 14, 38);

      let y = 52;

      // Summary box
      doc.setFillColor(243, 244, 246);
      doc.rect(14, y, pageW - 28, 30, 'F');
      doc.setTextColor(17, 24, 39);
      doc.setFontSize(11);
      doc.text('Management Credibility Summary', 20, y + 8);
      doc.setFontSize(10);
      doc.text(`Overall Grade: ${data.summary.latest_grade ?? 'N/A'}`, 20, y + 18);
      doc.text(`8Q Guidance Hit Rate: ${data.summary.guidance_hit_rate_8q?.toFixed(1) ?? 'N/A'}%`, 80, y + 18);
      doc.text(`Credibility Score: ${data.summary.overall_credibility?.toFixed(1) ?? 'N/A'}/100`, 150, y + 18);
      doc.text(`Promises Tracked (8Q): ${data.summary.promises_made_8q} | Met: ${data.summary.promises_met_8q}`, 20, y + 26);
      y += 38;

      // Credibility timeline table
      doc.setFontSize(12);
      doc.text('Credibility Timeline', 14, y);
      y += 6;
      autoTable(doc, {
        startY: y,
        head:  [['Period', 'Grade', 'Hit Rate', 'Overall', 'Promises', 'Met', 'Missed']],
        body:   data.credibility_timeline.map((r: Record<string, unknown>) => [
          r.period, r.grade, `${(r.hit_rate as number)?.toFixed(1) ?? '-'}%`,
          `${(r.overall as number)?.toFixed(0) ?? '-'}/100`,
          r.promises, r.met, r.missed,
        ]),
        theme: 'striped',
        headStyles: { fillColor: [17, 24, 39] },
        margin: { left: 14, right: 14 },
      });
      y = (doc as unknown as { lastAutoTable: { finalY: number } }).lastAutoTable.finalY + 12;

      // Auditor issues
      if (data.auditor_issues.length > 0) {
        if (y > 240) { doc.addPage(); y = 20; }
        doc.setFontSize(12);
        doc.text('Auditor Observations', 14, y);
        y += 6;
        autoTable(doc, {
          startY: y,
          head:  [['FY', 'Type', 'Severity', 'Issue', 'Risk Score']],
          body:   data.auditor_issues.map((c: Record<string, unknown>) => [
            c.fiscal_year, c.type, c.severity, c.title, `${((c.red_flag_score as number) * 100).toFixed(0)}%`,
          ]),
          theme: 'striped',
          headStyles: { fillColor: [185, 28, 28] },
          margin: { left: 14, right: 14 },
        });
        y = (doc as unknown as { lastAutoTable: { finalY: number } }).lastAutoTable.finalY + 12;
      }

      // Top RPTs
      if (data.top_rpts.length > 0) {
        if (y > 240) { doc.addPage(); y = 20; }
        doc.setFontSize(12);
        doc.text('Related Party Transaction Highlights', 14, y);
        y += 6;
        autoTable(doc, {
          startY: y,
          head:  [['FY', 'Counterparty', 'Type', '₹Cr', 'Risk']],
          body:   data.top_rpts.map((r: Record<string, unknown>) => [
            r.fiscal_year, r.counterparty, r.type,
            r.amount_cr ? Number(r.amount_cr).toFixed(0) : '-',
            `${((r.red_flag_score as number) * 100).toFixed(0)}%`,
          ]),
          theme: 'striped',
          headStyles: { fillColor: [124, 45, 18] },
          margin: { left: 14, right: 14 },
        });
      }

      // Footer
      const pages = doc.getNumberOfPages();
      for (let i = 1; i <= pages; i++) {
        doc.setPage(i);
        doc.setFontSize(8);
        doc.setTextColor(150);
        doc.text(`FinRptAnalyser | Promise vs Delivery Tracker | Page ${i}/${pages}`, 14, doc.internal.pageSize.getHeight() - 8);
      }

      doc.save(`${symbol}_Promise_Delivery_Report.pdf`);
    } catch (e) {
      console.error('Export error:', e);
    } finally {
      setExportLoading(false);
    }
  };

  const latest = dashboard?.latest_score;

  return (
    <div className="min-h-screen bg-gray-950 text-white">
      {/* ── Header ─────────────────────────────────────────── */}
      <div className="border-b border-gray-800 bg-gray-900">
        <div className="mx-auto max-w-7xl px-4 py-4">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            {/* Brand */}
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-purple-600">
                <TrendingUp className="h-5 w-5 text-white" />
              </div>
              <div>
                <h1 className="text-xl font-bold tracking-tight">Promise vs Delivery Tracker</h1>
                <p className="text-xs text-gray-400">Management credibility &amp; governance analysis</p>
              </div>
            </div>

            {/* Search */}
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
                <Input
                  value={inputSymbol}
                  onChange={e => setInputSymbol(e.target.value.toUpperCase())}
                  onKeyDown={e => e.key === 'Enter' && handleSearch()}
                  placeholder="Enter NSE/BSE symbol…"
                  className="w-52 bg-gray-800 border-gray-700 pl-9 text-white placeholder:text-gray-500"
                />
              </div>
              <Button onClick={handleSearch} disabled={loading} className="bg-indigo-600 hover:bg-indigo-700">
                {loading ? <RefreshCw className="h-4 w-4 animate-spin" /> : 'Analyse'}
              </Button>
              {symbol && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleExport}
                  disabled={exportLoading}
                  className="border-gray-700 text-gray-300 hover:bg-gray-800"
                >
                  <Download className="mr-1 h-4 w-4" />
                  {exportLoading ? 'Exporting…' : 'Export PDF'}
                </Button>
              )}
            </div>
          </div>

          {/* Quick picks */}
          <div className="mt-3 flex flex-wrap gap-2">
            {QUICK_COMPANIES.map(co => (
              <button
                key={co}
                onClick={() => { setInputSymbol(co); setSymbol(co); loadDashboard(co); }}
                className="rounded-full border border-gray-700 bg-gray-800 px-3 py-1 text-xs text-gray-300 hover:border-indigo-500 hover:text-white transition-colors"
              >
                {co}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="mx-auto max-w-7xl px-4 py-6">
        {/* ── Company header card (when loaded) ──────────────── */}
        {dashboard && (
          <div className="mb-6 rounded-2xl border border-gray-800 bg-gray-900 p-5">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
              {/* Company info */}
              <div>
                <div className="flex items-center gap-3">
                  <h2 className="text-2xl font-bold">{dashboard.company.name}</h2>
                  <Badge variant="secondary" className="bg-gray-700 text-gray-300">
                    {dashboard.company.symbol}
                  </Badge>
                  <Badge variant="secondary" className="bg-gray-700 text-gray-300">
                    {dashboard.company.exchange}
                  </Badge>
                  {dashboard.company.sector && (
                    <Badge variant="outline" className="border-gray-600 text-gray-400">
                      {dashboard.company.sector}
                    </Badge>
                  )}
                </div>
                <div className="mt-2 flex items-center gap-2 text-sm text-gray-400">
                  {trendIcon(latest?.credibility_trend)}
                  <span className="capitalize">{latest?.credibility_trend ?? 'Stable'} trend</span>
                  {dashboard.over_under_flag === 'over' && (
                    <Badge className="bg-red-900 text-red-300 border-red-700">⚠ Over-Promiser</Badge>
                  )}
                  {dashboard.over_under_flag === 'under' && (
                    <Badge className="bg-blue-900 text-blue-300 border-blue-700">✓ Conservative Guider</Badge>
                  )}
                </div>
              </div>

              {/* KPI cards */}
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <MiniKPICard
                  label="Credibility Grade"
                  value={latest?.credibility_grade ?? '—'}
                  sub={`Score: ${latest?.overall_credibility?.toFixed(0) ?? '—'}/100`}
                  accent={gradeColour[latest?.credibility_grade ?? ''] ?? 'bg-gray-600'}
                />
                <MiniKPICard
                  label="4Q Hit Rate"
                  value={dashboard.guidance_hit_rate_4q !== undefined
                    ? `${dashboard.guidance_hit_rate_4q.toFixed(0)}%`
                    : '—'}
                  sub="Last 4 quarters"
                  accent="bg-indigo-600"
                />
                <MiniKPICard
                  label="8Q Hit Rate"
                  value={dashboard.guidance_hit_rate_8q !== undefined
                    ? `${dashboard.guidance_hit_rate_8q.toFixed(0)}%`
                    : '—'}
                  sub="Last 8 quarters"
                  accent="bg-violet-600"
                />
                <MiniKPICard
                  label="Auditor Flags"
                  value={String(dashboard.auditor_comments.filter(c => ['high','critical'].includes(c.severity)).length)}
                  sub="High+ severity"
                  accent={dashboard.auditor_comments.filter(c => ['high','critical'].includes(c.severity)).length > 2 ? 'bg-red-600' : 'bg-emerald-600'}
                />
              </div>
            </div>

            {/* Top insights strip */}
            {insights.length > 0 && (
              <div className="mt-4 flex gap-2 overflow-x-auto pb-1">
                {insights.slice(0, 4).map((ins, i) => (
                  <div
                    key={i}
                    className={`flex-shrink-0 rounded-lg border px-3 py-2 text-xs max-w-xs ${
                      ins.severity === 'critical' ? 'border-red-700 bg-red-950 text-red-300' :
                      ins.severity === 'high'     ? 'border-orange-700 bg-orange-950 text-orange-300' :
                      ins.severity === 'medium'   ? 'border-yellow-700 bg-yellow-950 text-yellow-300' :
                                                    'border-gray-700 bg-gray-800 text-gray-300'
                    }`}
                  >
                    <div className="flex items-start gap-1">
                      <Star className="mt-0.5 h-3 w-3 flex-shrink-0" />
                      <span className="font-medium">{ins.title}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* ── Error state ────────────────────────────────────── */}
        {error && (
          <Card className="mb-6 border-red-800 bg-red-950">
            <CardContent className="pt-4 text-red-300">
              <AlertTriangle className="mb-1 inline h-4 w-4 mr-1" />
              {error}
            </CardContent>
          </Card>
        )}

        {/* ── Empty state ────────────────────────────────────── */}
        {!symbol && !loading && (
          <div className="flex flex-col items-center justify-center py-24 text-center">
            <div className="mb-4 flex h-20 w-20 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-600 to-purple-700">
              <TrendingUp className="h-10 w-10 text-white" />
            </div>
            <h3 className="mb-2 text-xl font-semibold">Management Credibility Analysis</h3>
            <p className="mb-6 max-w-md text-sm text-gray-400">
              Enter any NSE/BSE-listed Indian company symbol to analyse management promises,
              delivery track record, auditor comments, RPT risks and governance red flags.
            </p>
            <div className="flex flex-wrap justify-center gap-2">
              {QUICK_COMPANIES.map(co => (
                <button
                  key={co}
                  onClick={() => { setInputSymbol(co); setSymbol(co); loadDashboard(co); }}
                  className="rounded-lg border border-indigo-700 bg-indigo-900/40 px-4 py-2 text-sm font-medium text-indigo-300 hover:bg-indigo-900 transition"
                >
                  {co}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* ── Tabs ───────────────────────────────────────────── */}
        {symbol && (
          <Tabs value={activeTab} onValueChange={setActiveTab} className="space-y-4">
            <TabsList className="grid w-full grid-cols-5 bg-gray-900 border border-gray-800">
              <TabsTrigger value="chat"       className="data-[state=active]:bg-indigo-700 data-[state=active]:text-white">
                <MessageSquare className="mr-1 h-4 w-4" />Chat
              </TabsTrigger>
              <TabsTrigger value="dashboard"  className="data-[state=active]:bg-indigo-700 data-[state=active]:text-white">
                <LayoutDashboard className="mr-1 h-4 w-4" />Dashboard
              </TabsTrigger>
              <TabsTrigger value="timeline"   className="data-[state=active]:bg-indigo-700 data-[state=active]:text-white">
                <GitBranch className="mr-1 h-4 w-4" />Timeline
              </TabsTrigger>
              <TabsTrigger value="red-flags"  className="data-[state=active]:bg-indigo-700 data-[state=active]:text-white">
                <AlertTriangle className="mr-1 h-4 w-4" />Red Flags
              </TabsTrigger>
              <TabsTrigger value="documents"  className="data-[state=active]:bg-indigo-700 data-[state=active]:text-white">
                <FileText className="mr-1 h-4 w-4" />Documents
              </TabsTrigger>
            </TabsList>

            <TabsContent value="chat">
              <ChatTab symbol={symbol} companyName={dashboard?.company.name} />
            </TabsContent>
            <TabsContent value="dashboard">
              <DashboardTab dashboard={dashboard} insights={insights} loading={loading} />
            </TabsContent>
            <TabsContent value="timeline">
              <TimelineTab dashboard={dashboard} loading={loading} />
            </TabsContent>
            <TabsContent value="red-flags">
              <RedFlagsTab dashboard={dashboard} loading={loading} />
            </TabsContent>
            <TabsContent value="documents">
              <DocumentsTab symbol={symbol} companyId={dashboard?.company.id} />
            </TabsContent>
          </Tabs>
        )}
      </div>
    </div>
  );
}

// ── Mini KPI Card ─────────────────────────────────────────────
function MiniKPICard({
  label, value, sub, accent
}: { label: string; value: string; sub: string; accent: string }) {
  return (
    <div className="rounded-xl border border-gray-800 bg-gray-800/50 p-3">
      <p className="text-xs text-gray-400">{label}</p>
      <div className="mt-1 flex items-center gap-2">
        <div className={`h-2 w-2 rounded-full ${accent}`} />
        <span className="text-lg font-bold">{value}</span>
      </div>
      <p className="text-xs text-gray-500">{sub}</p>
    </div>
  );
}
