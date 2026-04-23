'use client';

// ============================================================
// Dashboard Tab — Credibility scores, hit rates, insights
// ============================================================
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge }    from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import {
  BarChart, Bar, LineChart, Line, XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, Cell, RadarChart, PolarGrid,
  PolarAngleAxis, Radar
} from 'recharts';
import { TrendingUp, TrendingDown, Minus, Star, AlertCircle, CheckCircle, XCircle, Clock } from 'lucide-react';
import type { CompanyDashboard, Insight } from '@/lib/promise-tracker/types';

interface Props {
  dashboard: CompanyDashboard | null;
  insights:  Insight[];
  loading:   boolean;
}

const deliveryColour: Record<string, string> = {
  met:            '#10b981',
  exceeded:       '#06b6d4',
  partially_met:  '#f59e0b',
  missed:         '#ef4444',
  deferred:       '#6366f1',
  pending:        '#6b7280',
  not_applicable: '#374151',
};

const deliveryIcon: Record<string, React.ReactNode> = {
  met:           <CheckCircle className="h-4 w-4 text-emerald-400" />,
  exceeded:      <CheckCircle className="h-4 w-4 text-cyan-400" />,
  partially_met: <Clock        className="h-4 w-4 text-amber-400" />,
  missed:        <XCircle      className="h-4 w-4 text-red-400" />,
  deferred:      <Clock        className="h-4 w-4 text-indigo-400" />,
};

const severityColour: Record<string, string> = {
  low:      'border-blue-800 bg-blue-950 text-blue-300',
  medium:   'border-yellow-800 bg-yellow-950 text-yellow-300',
  high:     'border-orange-800 bg-orange-950 text-orange-300',
  critical: 'border-red-800 bg-red-950 text-red-300',
};

export function DashboardTab({ dashboard, insights, loading }: Props) {
  if (loading || !dashboard) {
    return (
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {Array.from({ length: 6 }).map((_, i) => (
          <Card key={i} className="border-gray-800 bg-gray-900 animate-pulse h-48" />
        ))}
      </div>
    );
  }

  const { credibility_scores, latest_score, recent_actuals } = dashboard;

  // Prepare chart data
  const timelineData = credibility_scores
    .slice(0, 8)
    .reverse()
    .map(s => ({
      period:      `${s.fiscal_quarter} ${s.fiscal_year.slice(-2)}`,
      hit_rate:    s.guidance_hit_rate ?? 0,
      credibility: s.overall_credibility ?? 0,
      promises:    s.promises_made,
      met:         s.promises_met,
      missed:      s.promises_missed,
    }));

  // Radar data for latest score
  const radarData = latest_score ? [
    { metric: 'Delivery',     value: latest_score.delivery_score     ?? 0, fullMark: 100 },
    { metric: 'Auditor',      value: latest_score.auditor_score      ?? 0, fullMark: 100 },
    { metric: 'RPT Risk',     value: latest_score.rpt_score          ?? 0, fullMark: 100 },
    { metric: 'Transparency', value: latest_score.transparency_score ?? 0, fullMark: 100 },
    { metric: 'Consistency',  value: latest_score.consistency_score  ?? 0, fullMark: 100 },
  ] : [];

  // Category breakdown from actuals
  const categoryMap = new Map<string, { met: number; missed: number; partial: number }>();
  recent_actuals.forEach(a => {
    const cat = a.promise?.category ?? 'other';
    const entry = categoryMap.get(cat) ?? { met: 0, missed: 0, partial: 0 };
    if (['met','exceeded'].includes(a.delivery_status)) entry.met++;
    else if (a.delivery_status === 'missed')           entry.missed++;
    else if (a.delivery_status === 'partially_met')    entry.partial++;
    categoryMap.set(cat, entry);
  });

  const categoryData = Array.from(categoryMap.entries()).map(([cat, v]) => ({
    category: cat.replace(/_/g, ' '),
    ...v,
    total: v.met + v.missed + v.partial,
  })).sort((a, b) => b.total - a.total).slice(0, 8);

  return (
    <div className="space-y-6">
      {/* ── Row 1: Score cards ─────────────────────────────── */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <ScoreCard
          title="Overall Credibility"
          value={`${latest_score?.overall_credibility?.toFixed(0) ?? '—'}/100`}
          grade={latest_score?.credibility_grade}
          sub={`Trend: ${latest_score?.credibility_trend ?? 'N/A'}`}
          progress={latest_score?.overall_credibility}
        />
        <ScoreCard
          title="Delivery Score"
          value={`${latest_score?.delivery_score?.toFixed(0) ?? '—'}/100`}
          sub="Promise vs actual"
          progress={latest_score?.delivery_score}
          progressColour="bg-indigo-600"
        />
        <ScoreCard
          title="Auditor Risk Score"
          value={`${latest_score?.auditor_score?.toFixed(0) ?? '—'}/100`}
          sub="Inverse of audit risk"
          progress={latest_score?.auditor_score}
          progressColour="bg-purple-600"
          invert
        />
        <ScoreCard
          title="RPT Risk Score"
          value={`${latest_score?.rpt_score?.toFixed(0) ?? '—'}/100`}
          sub="Inverse of RPT risk"
          progress={latest_score?.rpt_score}
          progressColour="bg-violet-600"
          invert
        />
      </div>

      {/* ── Row 2: Charts ─────────────────────────────────── */}
      <div className="grid gap-4 lg:grid-cols-3">
        {/* Credibility trend line */}
        <Card className="col-span-2 border-gray-800 bg-gray-900">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm text-gray-300">Credibility &amp; Hit Rate — 8-Quarter Trend</CardTitle>
          </CardHeader>
          <CardContent>
            <ResponsiveContainer width="100%" height={220}>
              <LineChart data={timelineData} margin={{ top: 5, right: 10, bottom: 5, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                <XAxis dataKey="period" tick={{ fill: '#9ca3af', fontSize: 11 }} />
                <YAxis tick={{ fill: '#9ca3af', fontSize: 11 }} domain={[0, 100]} />
                <Tooltip
                  contentStyle={{ background: '#111827', border: '1px solid #374151', borderRadius: 8 }}
                  labelStyle={{ color: '#f9fafb' }}
                />
                <Line type="monotone" dataKey="credibility" stroke="#6366f1" strokeWidth={2} name="Credibility Score" dot={{ fill: '#6366f1', r: 3 }} />
                <Line type="monotone" dataKey="hit_rate"    stroke="#10b981" strokeWidth={2} name="Guidance Hit Rate" dot={{ fill: '#10b981', r: 3 }} strokeDasharray="5 5" />
              </LineChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        {/* Radar chart */}
        <Card className="border-gray-800 bg-gray-900">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm text-gray-300">Latest Quarter Scorecard</CardTitle>
          </CardHeader>
          <CardContent>
            {radarData.length > 0 ? (
              <ResponsiveContainer width="100%" height={220}>
                <RadarChart data={radarData}>
                  <PolarGrid stroke="#374151" />
                  <PolarAngleAxis dataKey="metric" tick={{ fill: '#9ca3af', fontSize: 11 }} />
                  <Radar name="Score" dataKey="value" stroke="#6366f1" fill="#6366f1" fillOpacity={0.3} />
                </RadarChart>
              </ResponsiveContainer>
            ) : (
              <div className="flex items-center justify-center h-[220px] text-gray-600 text-sm">No score data</div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* ── Row 3: Promises by category ───────────────────── */}
      {categoryData.length > 0 && (
        <Card className="border-gray-800 bg-gray-900">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm text-gray-300">Guidance Delivery by Category</CardTitle>
          </CardHeader>
          <CardContent>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={categoryData} margin={{ top: 5, right: 10, bottom: 20, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                <XAxis dataKey="category" tick={{ fill: '#9ca3af', fontSize: 10 }} angle={-25} textAnchor="end" />
                <YAxis tick={{ fill: '#9ca3af', fontSize: 11 }} />
                <Tooltip
                  contentStyle={{ background: '#111827', border: '1px solid #374151', borderRadius: 8 }}
                />
                <Bar dataKey="met"     fill="#10b981" stackId="a" name="Met/Exceeded" radius={[0,0,0,0]} />
                <Bar dataKey="partial" fill="#f59e0b" stackId="a" name="Partially Met" />
                <Bar dataKey="missed"  fill="#ef4444" stackId="a" name="Missed" radius={[4,4,0,0]} />
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>
      )}

      {/* ── Row 4: Recent Promise/Delivery cards ──────────── */}
      {recent_actuals.length > 0 && (
        <div>
          <h3 className="mb-3 text-sm font-semibold text-gray-400 uppercase tracking-wide">Recent Promise Evaluations</h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {recent_actuals.slice(0, 9).map(a => (
              <PromiseActualCard key={a.id} item={a} />
            ))}
          </div>
        </div>
      )}

      {/* ── Row 5: Auto-generated insights ────────────────── */}
      {insights.length > 0 && (
        <div>
          <h3 className="mb-3 text-sm font-semibold text-gray-400 uppercase tracking-wide">
            <Star className="inline mr-1 h-4 w-4 text-yellow-500" />
            AI-Generated Insights
          </h3>
          <div className="grid gap-3 sm:grid-cols-2">
            {insights.map((ins, i) => (
              <InsightCard key={i} insight={ins} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ── Sub-components ────────────────────────────────────────────
function ScoreCard({ title, value, grade, sub, progress, progressColour = 'bg-emerald-600', invert = false }: {
  title: string; value: string; grade?: string; sub: string;
  progress?: number; progressColour?: string; invert?: boolean;
}) {
  const displayProgress = invert && progress !== undefined ? 100 - progress : progress;
  return (
    <Card className="border-gray-800 bg-gray-900">
      <CardContent className="pt-5 pb-4">
        <p className="text-xs text-gray-400 mb-1">{title}</p>
        <div className="flex items-center gap-2">
          <span className="text-2xl font-bold text-white">{value}</span>
          {grade && (
            <span className={`rounded-md px-2 py-0.5 text-sm font-bold ${{
              'A+': 'bg-emerald-700 text-white', A: 'bg-green-700 text-white',
              'B+': 'bg-lime-700 text-white',    B: 'bg-yellow-700 text-white',
              C:    'bg-orange-700 text-white',   D: 'bg-red-700 text-white',
              F:    'bg-red-900 text-white',
            }[grade] ?? 'bg-gray-700 text-white'}`}>{grade}</span>
          )}
        </div>
        {progress !== undefined && (
          <Progress value={displayProgress} className="mt-2 h-1.5 bg-gray-700" />
        )}
        <p className="mt-1 text-xs text-gray-500">{sub}</p>
      </CardContent>
    </Card>
  );
}

function PromiseActualCard({ item }: { item: NonNullable<CompanyDashboard['recent_actuals']>[0] }) {
  const status = item.delivery_status;
  const colours: Record<string, string> = {
    met:           'border-emerald-800 bg-emerald-950/40',
    exceeded:      'border-cyan-800 bg-cyan-950/40',
    partially_met: 'border-amber-800 bg-amber-950/40',
    missed:        'border-red-800 bg-red-950/40',
    default:       'border-gray-700 bg-gray-800/40',
  };

  return (
    <Card className={`border ${colours[status] ?? colours.default}`}>
      <CardContent className="p-3">
        <div className="flex items-start justify-between gap-2 mb-2">
          <div className="flex items-center gap-1.5">
            {deliveryIcon[status]}
            <span className="text-xs font-semibold capitalize text-white">
              {status.replace(/_/g, ' ')}
            </span>
          </div>
          <span className="text-xs text-gray-500">
            {item.promise?.fiscal_quarter} {item.promise?.fiscal_year}
          </span>
        </div>

        <p className="text-xs text-gray-300 line-clamp-2 mb-2">
          {item.promise?.raw_quote ?? 'No quote available'}
        </p>

        <div className="flex items-center justify-between">
          <Badge variant="outline" className="text-xs border-gray-600 text-gray-400 capitalize">
            {item.promise?.category?.replace(/_/g, ' ') ?? 'other'}
          </Badge>
          {item.variance_pct !== undefined && item.variance_pct !== null && (
            <span className={`text-xs font-medium ${item.variance_pct >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
              {item.variance_pct >= 0 ? '+' : ''}{item.variance_pct.toFixed(1)}%
            </span>
          )}
        </div>

        {item.llm_analysis && (
          <p className="mt-2 text-xs text-gray-500 line-clamp-2 italic">{item.llm_analysis}</p>
        )}
      </CardContent>
    </Card>
  );
}

function InsightCard({ insight }: { insight: Insight }) {
  return (
    <Card className={`border ${severityColour[insight.severity]}`}>
      <CardContent className="p-4">
        <div className="flex items-start gap-2 mb-1">
          <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0 opacity-80" />
          <p className="text-sm font-semibold">{insight.title}</p>
        </div>
        <p className="text-xs leading-relaxed opacity-80">{insight.body}</p>
        <div className="mt-2 flex items-center gap-2">
          <Badge variant="outline" className="text-xs border-current capitalize">
            {insight.type.replace(/_/g, ' ')}
          </Badge>
          <Badge variant="outline" className="text-xs border-current uppercase">
            {insight.severity}
          </Badge>
        </div>
      </CardContent>
    </Card>
  );
}
