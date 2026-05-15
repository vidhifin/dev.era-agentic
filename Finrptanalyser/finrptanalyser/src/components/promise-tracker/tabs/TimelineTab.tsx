'use client';

// ============================================================
// Timeline Tab — Quarter-by-quarter promise vs delivery view
// ============================================================
import { useState, useMemo } from 'react';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ChevronDown, ChevronRight, CheckCircle, XCircle, Clock, TrendingUp, TrendingDown, Minus } from 'lucide-react';
import type { CompanyDashboard, ManagementPromise, PromiseActual } from '@/lib/promise-tracker/types';

interface Props {
  dashboard: CompanyDashboard | null;
  loading: boolean;
}

const STATUS_CONFIG = {
  met:            { label: 'Met',           icon: <CheckCircle className="h-3.5 w-3.5 text-emerald-400" />, dot: 'bg-emerald-500' },
  exceeded:       { label: 'Exceeded',      icon: <CheckCircle className="h-3.5 w-3.5 text-cyan-400" />,    dot: 'bg-cyan-500' },
  partially_met:  { label: 'Partial',       icon: <Clock        className="h-3.5 w-3.5 text-amber-400" />,  dot: 'bg-amber-500' },
  missed:         { label: 'Missed',        icon: <XCircle      className="h-3.5 w-3.5 text-red-400" />,    dot: 'bg-red-500' },
  deferred:       { label: 'Deferred',      icon: <Clock        className="h-3.5 w-3.5 text-indigo-400" />, dot: 'bg-indigo-500' },
  pending:        { label: 'Pending',       icon: <Clock        className="h-3.5 w-3.5 text-gray-400" />,   dot: 'bg-gray-500' },
  not_applicable: { label: 'N/A',          icon: <Minus        className="h-3.5 w-3.5 text-gray-500" />,   dot: 'bg-gray-600' },
};

interface PeriodGroup {
  fiscal_year:    string;
  fiscal_quarter: string;
  label:          string;
  promises:       ManagementPromise[];
  actuals:        PromiseActual[];
  hit_rate?:      number;
  credibility?:   number;
  grade?:         string;
}

export function TimelineTab({ dashboard, loading }: Props) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [filter, setFilter]     = useState<string>('all');

  const periods = useMemo(() => {
    if (!dashboard) return [];

    // Group promises and actuals by period
    const map = new Map<string, PeriodGroup>();

    dashboard.recent_promises.forEach(p => {
      const key = `${p.fiscal_year}-${p.fiscal_quarter}`;
      if (!map.has(key)) {
        map.set(key, {
          fiscal_year:    p.fiscal_year,
          fiscal_quarter: p.fiscal_quarter,
          label:          `${p.fiscal_quarter} ${p.fiscal_year}`,
          promises:       [],
          actuals:        [],
        });
      }
      map.get(key)!.promises.push(p);
    });

    dashboard.recent_actuals.forEach(a => {
      const promise = a.promise;
      if (!promise) return;
      const key = `${promise.fiscal_year}-${promise.fiscal_quarter}`;
      if (map.has(key)) {
        const existing = map.get(key)!.actuals;
        if (!existing.find(x => x.id === a.id)) {
          existing.push(a);
        }
      }
    });

    // Merge credibility scores
    dashboard.credibility_scores.forEach(s => {
      const key = `${s.fiscal_year}-${s.fiscal_quarter}`;
      if (map.has(key)) {
        const g = map.get(key)!;
        g.hit_rate    = s.guidance_hit_rate ?? undefined;
        g.credibility = s.overall_credibility ?? undefined;
        g.grade       = s.credibility_grade ?? undefined;
      }
    });

    // Sort by most recent first
    return Array.from(map.values()).sort((a, b) => {
      const ay = parseInt(a.fiscal_year.replace('FY', '')) * 10 + parseInt(a.fiscal_quarter.replace('Q', ''));
      const by = parseInt(b.fiscal_year.replace('FY', '')) * 10 + parseInt(b.fiscal_quarter.replace('Q', ''));
      return by - ay;
    });
  }, [dashboard]);

  const filteredPeriods = useMemo(() => {
    if (filter === 'all') return periods;
    return periods.filter(p =>
      p.actuals.some(a => {
        if (filter === 'missed')  return a.delivery_status === 'missed';
        if (filter === 'met')     return ['met','exceeded'].includes(a.delivery_status);
        if (filter === 'partial') return a.delivery_status === 'partially_met';
        return true;
      })
    );
  }, [periods, filter]);

  const toggleExpand = (key: string) => {
    setExpanded(prev => {
      const next = new Set(prev);
      next.has(key) ? next.delete(key) : next.add(key);
      return next;
    });
  };

  if (loading || !dashboard) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 4 }).map((_, i) => (
          <Card key={i} className="border-gray-800 bg-gray-900 h-24 animate-pulse" />
        ))}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Filter bar */}
      <div className="flex items-center gap-2">
        <span className="text-xs text-gray-500">Filter:</span>
        {['all', 'met', 'partial', 'missed'].map(f => (
          <Button
            key={f}
            variant={filter === f ? 'default' : 'outline'}
            size="sm"
            onClick={() => setFilter(f)}
            className={filter === f
              ? 'bg-indigo-700 text-white text-xs h-7'
              : 'border-gray-700 text-gray-400 text-xs h-7 hover:bg-gray-800'
            }
          >
            {f === 'all' ? 'All' : f.charAt(0).toUpperCase() + f.slice(1)}
          </Button>
        ))}
        <span className="ml-auto text-xs text-gray-500">{filteredPeriods.length} quarters</span>
      </div>

      {/* Legend */}
      <div className="flex flex-wrap gap-4 text-xs text-gray-400">
        {Object.entries(STATUS_CONFIG).filter(([k]) => !['pending','not_applicable'].includes(k)).map(([k, v]) => (
          <div key={k} className="flex items-center gap-1.5">
            <div className={`h-2 w-2 rounded-full ${v.dot}`} />
            {v.label}
          </div>
        ))}
      </div>

      {/* Timeline entries */}
      {filteredPeriods.length === 0 && (
        <div className="py-16 text-center text-sm text-gray-500">
          No timeline data available. Ingest documents to see quarter-by-quarter tracking.
        </div>
      )}

      <div className="relative">
        {/* Vertical line */}
        <div className="absolute left-6 top-0 bottom-0 w-px bg-gray-800" />

        <div className="space-y-4 pl-14">
          {filteredPeriods.map(period => {
            const key       = `${period.fiscal_year}-${period.fiscal_quarter}`;
            const isExpanded = expanded.has(key);
            const metCount   = period.actuals.filter(a => ['met','exceeded'].includes(a.delivery_status)).length;
            const missCount  = period.actuals.filter(a => a.delivery_status === 'missed').length;
            const partCount  = period.actuals.filter(a => a.delivery_status === 'partially_met').length;

            return (
              <div key={key} className="relative">
                {/* Timeline dot */}
                <div className={`absolute -left-8 top-4 h-4 w-4 rounded-full border-2 border-gray-900 ${
                  period.grade === 'A+' || period.grade === 'A' ? 'bg-emerald-500' :
                  period.grade === 'B+' || period.grade === 'B' ? 'bg-yellow-500' :
                  period.grade === 'C'                          ? 'bg-orange-500' :
                  period.grade                                  ? 'bg-red-500' : 'bg-gray-600'
                }`} />

                <Card className="border-gray-800 bg-gray-900 hover:border-gray-700 transition-colors">
                  <button
                    className="w-full text-left"
                    onClick={() => toggleExpand(key)}
                  >
                    <CardContent className="p-4">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-3">
                          {isExpanded
                            ? <ChevronDown className="h-4 w-4 text-gray-400" />
                            : <ChevronRight className="h-4 w-4 text-gray-400" />
                          }
                          <div>
                            <span className="font-semibold text-white">{period.label}</span>
                            <span className="ml-3 text-xs text-gray-500">
                              {period.promises.length} promise{period.promises.length !== 1 ? 's' : ''}
                            </span>
                          </div>
                          {period.grade && (
                            <Badge className={`text-xs ${{
                              'A+': 'bg-emerald-700', A: 'bg-green-700', 'B+': 'bg-lime-700',
                               B:  'bg-yellow-700',  C: 'bg-orange-700',  D:  'bg-red-700',   F: 'bg-red-900',
                            }[period.grade] ?? 'bg-gray-700'} text-white border-0`}>
                              {period.grade}
                            </Badge>
                          )}
                        </div>

                        <div className="flex items-center gap-3">
                          {/* Mini delivery bar */}
                          {period.actuals.length > 0 && (
                            <div className="flex items-center gap-2">
                              <div className="flex gap-0.5 h-4 w-20 rounded overflow-hidden">
                                {metCount  > 0 && <div className="bg-emerald-500" style={{ width: `${metCount  / period.actuals.length * 100}%` }} />}
                                {partCount > 0 && <div className="bg-amber-500"   style={{ width: `${partCount / period.actuals.length * 100}%` }} />}
                                {missCount > 0 && <div className="bg-red-500"     style={{ width: `${missCount / period.actuals.length * 100}%` }} />}
                              </div>
                              <span className="text-xs text-gray-400">
                                {period.hit_rate !== undefined ? `${period.hit_rate.toFixed(0)}%` : '—'}
                              </span>
                            </div>
                          )}
                          {period.credibility !== undefined && (
                            <span className="text-xs text-gray-500">
                              {period.credibility.toFixed(0)}/100
                            </span>
                          )}
                        </div>
                      </div>
                    </CardContent>
                  </button>

                  {/* Expanded content */}
                  {isExpanded && (
                    <div className="border-t border-gray-800 px-4 pb-4">
                      {/* Promises grid */}
                      {period.promises.length > 0 && (
                        <div className="mt-4 space-y-2">
                          <h4 className="text-xs font-semibold text-gray-500 uppercase tracking-wide">Promises Made</h4>
                          <div className="grid gap-2 sm:grid-cols-2">
                            {period.promises.map(p => {
                              // Find matching actual
                              const actual = dashboard.recent_actuals.find(
                                a => a.promise_id === p.id
                              );
                              const cfg = STATUS_CONFIG[actual?.delivery_status ?? 'pending'];

                              return (
                                <div
                                  key={p.id}
                                  className="rounded-lg border border-gray-700 bg-gray-800/50 p-3"
                                >
                                  <div className="flex items-start justify-between gap-2 mb-1">
                                    <Badge variant="outline" className="text-xs border-gray-600 text-gray-400 capitalize">
                                      {p.category.replace(/_/g, ' ')}
                                    </Badge>
                                    <div className="flex items-center gap-1">
                                      {cfg.icon}
                                      <span className="text-xs text-gray-400">{cfg.label}</span>
                                    </div>
                                  </div>

                                  <p className="text-xs text-gray-300 line-clamp-3 mb-2">
                                    &ldquo;{p.raw_quote}&rdquo;
                                  </p>

                                  {p.speaker_name && (
                                    <p className="text-xs text-gray-500">
                                      — {p.speaker_name}{p.speaker_role ? `, ${p.speaker_role}` : ''}
                                    </p>
                                  )}

                                  {p.guidance_value && (
                                    <div className="mt-1 flex items-center gap-1">
                                      <span className="text-xs text-indigo-400 font-medium">
                                        Guidance: {p.guidance_direction} {p.guidance_value}{p.guidance_unit}
                                      </span>
                                    </div>
                                  )}

                                  {actual?.llm_analysis && (
                                    <p className="mt-2 text-xs text-gray-500 italic border-t border-gray-700 pt-2">
                                      {actual.llm_analysis}
                                    </p>
                                  )}

                                  {actual?.variance_pct !== undefined && actual.variance_pct !== null && (
                                    <div className="mt-1 flex items-center gap-1">
                                      {actual.variance_pct >= 0
                                        ? <TrendingUp className="h-3 w-3 text-emerald-400" />
                                        : <TrendingDown className="h-3 w-3 text-red-400" />
                                      }
                                      <span className={`text-xs font-medium ${actual.variance_pct >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                                        {actual.variance_pct >= 0 ? '+' : ''}{actual.variance_pct.toFixed(1)}% vs guidance
                                      </span>
                                    </div>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </Card>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
