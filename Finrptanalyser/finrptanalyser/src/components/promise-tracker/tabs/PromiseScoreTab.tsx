'use client';

import { useState, useEffect } from 'react';
import { Loader2, CheckCircle2, XCircle, MinusCircle, AlertCircle, TrendingUp } from 'lucide-react';

// ── Types matching promise_score_route.py response ────────────────────────────

interface PromiseItem {
  metric:         string;
  target_value:   string;
  time_horizon?:  string;
  promise_text:   string;
  doc_type?:      string;
  is_measurable?: boolean;
  verdict:        'MET' | 'MISSED' | 'UNMEASURED';
  actual_value:   string;
  actual_text:    string;
  reasoning:      string;
  source_year:    number;
  delivery_year:  number;
}

interface ScoreSummary {
  total_promises:    number;
  met:               number;
  missed:            number;
  unmeasured:        number;
  measurable:        number;
  delivery_rate_pct: number | null;
  label:             string;
}

interface PromiseScoreResponse {
  symbol:        string;
  promise_year:  number;
  delivery_year: number;
  data_coverage?: Record<string, number>;
  summary?:      ScoreSummary;
  breakdown?:    PromiseItem[];
  message?:      string;
  error?:        string;
}

// ── Props ─────────────────────────────────────────────────────────────────────

interface PromiseScoreTabProps {
  symbol:      string;
  triggerKey:  number;   // bump to re-run calculation
  promiseYear?:  number;
  deliveryYear?: number;
}

// ── Verdict config ────────────────────────────────────────────────────────────

const VERDICT = {
  MET: {
    icon:  CheckCircle2,
    label: 'Met',
    bg:    'bg-emerald-50',
    border:'border-emerald-200',
    text:  'text-emerald-700',
    badge: 'bg-emerald-100 text-emerald-700',
  },
  MISSED: {
    icon:  XCircle,
    label: 'Missed',
    bg:    'bg-rose-50',
    border:'border-rose-200',
    text:  'text-rose-700',
    badge: 'bg-rose-100 text-rose-700',
  },
  UNMEASURED: {
    icon:  MinusCircle,
    label: 'Unmeasured',
    bg:    'bg-gray-50',
    border:'border-gray-200',
    text:  'text-gray-500',
    badge: 'bg-gray-100 text-gray-500',
  },
};

function scoreColour(rate: number | null) {
  if (rate === null) return 'text-gray-400';
  if (rate >= 80)    return 'text-emerald-600';
  if (rate >= 60)    return 'text-amber-500';
  return 'text-rose-600';
}

function scoreBg(rate: number | null) {
  if (rate === null) return 'bg-gray-50';
  if (rate >= 80)    return 'bg-emerald-50';
  if (rate >= 60)    return 'bg-amber-50';
  return 'bg-rose-50';
}

// ── Component ─────────────────────────────────────────────────────────────────

export function PromiseScoreTab({
  symbol,
  triggerKey,
  promiseYear  = 2024,
  deliveryYear = 2025,
}: PromiseScoreTabProps) {
  const [data,    setData]    = useState<PromiseScoreResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error,   setError]   = useState<string | null>(null);

  useEffect(() => {
    if (!symbol) return;

    setLoading(true);
    setError(null);
    setData(null);

    const url = `/api/era-promise-score?symbol=${encodeURIComponent(symbol)}&promise_year=${promiseYear}&delivery_year=${deliveryYear}`;

    fetch(url)
      .then(r => r.json())
      .then((d: PromiseScoreResponse) => {
        if (d.error) setError(d.error);
        else setData(d);
      })
      .catch(e => setError(e instanceof Error ? e.message : 'Request failed'))
      .finally(() => setLoading(false));
  }, [symbol, triggerKey, promiseYear, deliveryYear]);

  // ── Loading ──────────────────────────────────────────────────────────────────
  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-20 gap-4 text-center">
        <Loader2 className="h-8 w-8 animate-spin text-indigo-500" />
        <p className="text-sm font-medium text-[#1a1f36]">
          Calculating promise vs delivery score for {symbol}…
        </p>
        <p className="text-xs text-[#9ca3af] max-w-sm">
          Extracting FY{promiseYear} commitments and scoring against FY{deliveryYear} results.
          This takes 30–60 seconds.
        </p>
      </div>
    );
  }

  // ── Error ────────────────────────────────────────────────────────────────────
  if (error) {
    return (
      <div className="flex flex-col items-center justify-center py-16 gap-3">
        <AlertCircle className="h-8 w-8 text-rose-400" />
        <p className="text-sm font-semibold text-rose-700">Score calculation failed</p>
        <p className="text-xs text-[#6e7891] max-w-md text-center">{error}</p>
      </div>
    );
  }

  // ── Empty / idle ─────────────────────────────────────────────────────────────
  if (!data) {
    return (
      <div className="flex flex-col items-center justify-center py-20 gap-3 text-center">
        <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-purple-600 shadow">
          <TrendingUp className="h-7 w-7 text-white" />
        </div>
        <p className="text-sm font-semibold text-[#1a1f36]">Promise vs Delivery Score</p>
        <p className="text-xs text-[#9ca3af] max-w-sm">
          Click <strong>Analyse</strong> to extract FY{promiseYear} management commitments and
          score delivery against FY{deliveryYear} results.
        </p>
      </div>
    );
  }

  // ── No promises found ─────────────────────────────────────────────────────────
  if (data.message && !data.breakdown?.length) {
    return (
      <div className="flex flex-col items-center justify-center py-16 gap-3">
        <MinusCircle className="h-8 w-8 text-amber-400" />
        <p className="text-sm font-semibold text-amber-700">{data.message}</p>
        <p className="text-xs text-[#9ca3af]">
          FY{promiseYear} documents for {symbol} did not contain measurable targets.
        </p>
      </div>
    );
  }

  const s = data.summary!;
  const breakdown = data.breakdown ?? [];

  // Sort: MET → MISSED → UNMEASURED
  const verdictOrder = { MET: 0, MISSED: 1, UNMEASURED: 2 };
  const sorted = [...breakdown].sort(
    (a, b) => verdictOrder[a.verdict] - verdictOrder[b.verdict]
  );

  // ── Results ──────────────────────────────────────────────────────────────────
  return (
    <div className="space-y-4">

      {/* ── Score summary card ── */}
      <div className={`rounded-xl border p-5 ${scoreBg(s.delivery_rate_pct)} border-[#e1e4e8]`}>
        <div className="flex flex-col sm:flex-row sm:items-center gap-4">

          {/* Big number */}
          <div className="flex items-baseline gap-2">
            <span className={`text-5xl font-black ${scoreColour(s.delivery_rate_pct)}`}>
              {s.delivery_rate_pct !== null ? `${s.delivery_rate_pct}%` : '—'}
            </span>
            <span className={`text-lg font-semibold ${scoreColour(s.delivery_rate_pct)}`}>
              {s.label}
            </span>
          </div>

          {/* Divider */}
          <div className="hidden sm:block h-12 w-px bg-[#e1e4e8]" />

          {/* Counts */}
          <div className="flex items-center gap-3 flex-wrap">
            <CountChip count={s.met}         label="Met"         colour="bg-emerald-100 text-emerald-700" />
            <CountChip count={s.missed}      label="Missed"      colour="bg-rose-100 text-rose-700"     />
            <CountChip count={s.unmeasured}  label="Unmeasured"  colour="bg-gray-100 text-gray-500"     />
          </div>

          {/* Footnote */}
          <p className="sm:ml-auto text-xs text-[#9ca3af] shrink-0">
            FY{data.promise_year} promises → FY{data.delivery_year} delivery
            {s.measurable > 0 && (
              <> · {s.measurable} measurable</>
            )}
          </p>
        </div>
      </div>

      {/* ── Breakdown ── */}
      <div className="space-y-3">
        {sorted.map((item, idx) => {
          const v = VERDICT[item.verdict];
          const Icon = v.icon;
          return (
            <div
              key={idx}
              className={`rounded-xl border ${v.border} ${v.bg} p-4 space-y-3`}
            >
              {/* Header row */}
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <Icon className={`h-4 w-4 shrink-0 ${v.text}`} />
                  <span className="font-semibold text-sm text-[#1a1f36] truncate">
                    {item.metric}
                  </span>
                  {item.doc_type && (
                    <span className="text-[10px] rounded-full bg-white border border-[#e1e4e8] px-1.5 py-0.5 text-[#6e7891] shrink-0">
                      {item.doc_type.replace('_', ' ')}
                    </span>
                  )}
                </div>
                <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold ${v.badge}`}>
                  {v.label}
                </span>
              </div>

              {/* Target → Actual */}
              <div className="grid grid-cols-2 gap-3 text-xs">
                <div className="rounded-lg bg-white/70 border border-[#e1e4e8] px-3 py-2">
                  <p className="text-[10px] font-semibold uppercase tracking-wide text-[#9ca3af] mb-0.5">
                    FY{item.source_year} Target
                  </p>
                  <p className="font-semibold text-[#1a1f36]">{item.target_value}</p>
                </div>
                <div className="rounded-lg bg-white/70 border border-[#e1e4e8] px-3 py-2">
                  <p className="text-[10px] font-semibold uppercase tracking-wide text-[#9ca3af] mb-0.5">
                    FY{item.delivery_year} Actual
                  </p>
                  <p className={`font-semibold ${item.verdict === 'MET' ? 'text-emerald-700' : item.verdict === 'MISSED' ? 'text-rose-700' : 'text-gray-500'}`}>
                    {item.actual_value}
                  </p>
                </div>
              </div>

              {/* Quotes */}
              {item.promise_text && (
                <blockquote className="text-xs italic text-[#6e7891] border-l-2 border-[#e1e4e8] pl-3">
                  &ldquo;{item.promise_text}&rdquo;
                </blockquote>
              )}
              {item.actual_text && item.actual_text !== '' && (
                <blockquote className={`text-xs italic border-l-2 pl-3 ${v.text} border-current opacity-70`}>
                  &ldquo;{item.actual_text}&rdquo;
                </blockquote>
              )}

              {/* Reasoning */}
              {item.reasoning && (
                <p className="text-xs text-[#6e7891] leading-relaxed">
                  {item.reasoning}
                </p>
              )}
            </div>
          );
        })}
      </div>

      {/* Footer */}
      <p className="text-[10px] text-[#9ca3af] text-center pb-2">
        Extracted by Claude Haiku from era_docs.duckdb · Scores are AI-generated estimates
      </p>
    </div>
  );
}

function CountChip({ count, label, colour }: { count: number; label: string; colour: string }) {
  return (
    <div className={`flex items-center gap-1.5 rounded-full px-3 py-1 ${colour}`}>
      <span className="text-lg font-bold leading-none">{count}</span>
      <span className="text-xs font-medium">{label}</span>
    </div>
  );
}
