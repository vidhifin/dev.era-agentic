'use client';

// ============================================================
// Red Flags Tab — Auditor comments, RPTs, unusual events
// ============================================================
import { useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge }   from '@/components/ui/badge';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { Progress } from '@/components/ui/progress';
import {
  AlertTriangle, Shield, Users, Zap,
  ChevronDown, ChevronUp, ExternalLink
} from 'lucide-react';
import type { CompanyDashboard, AuditorComment, RelatedPartyTransaction, UnusualEvent } from '@/lib/promise-tracker/types';

interface Props {
  dashboard: CompanyDashboard | null;
  loading: boolean;
}

const SEVERITY_CONFIG = {
  critical: { label: 'Critical', className: 'bg-red-600 text-white border-0', barColour: '#dc2626' },
  high:     { label: 'High',     className: 'bg-orange-600 text-white border-0', barColour: '#ea580c' },
  medium:   { label: 'Medium',   className: 'bg-yellow-600 text-white border-0', barColour: '#ca8a04' },
  low:      { label: 'Low',      className: 'bg-blue-700 text-white border-0', barColour: '#2563eb' },
};

export function RedFlagsTab({ dashboard, loading }: Props) {
  if (loading || !dashboard) {
    return (
      <div className="grid gap-4">
        {Array.from({ length: 3 }).map((_, i) => (
          <Card key={i} className="border-gray-800 bg-gray-900 h-32 animate-pulse" />
        ))}
      </div>
    );
  }

  const { auditor_comments, top_rpTs, unusual_events } = dashboard;

  const criticalCount = [
    ...auditor_comments.filter(c => c.severity === 'critical'),
    ...unusual_events.filter(e => e.severity === 'critical'),
  ].length;

  const highCount = [
    ...auditor_comments.filter(c => c.severity === 'high'),
    ...top_rpTs.filter(r => (r.red_flag_score ?? 0) > 0.7),
    ...unusual_events.filter(e => e.severity === 'high'),
  ].length;

  // Overall risk score
  const avgAuditScore = auditor_comments.length
    ? auditor_comments.reduce((s, c) => s + (c.red_flag_score ?? 0), 0) / auditor_comments.length
    : 0;
  const avgRPTScore = top_rpTs.length
    ? top_rpTs.reduce((s, r) => s + (r.red_flag_score ?? 0), 0) / top_rpTs.length
    : 0;
  const overallRisk = ((avgAuditScore * 0.45) + (avgRPTScore * 0.30) + (unusual_events.length > 0 ? 0.25 : 0)) * 100;

  return (
    <div className="space-y-6">
      {/* Risk summary cards */}
      <div className="grid gap-4 sm:grid-cols-4">
        <RiskSummaryCard
          title="Overall Governance Risk"
          value={`${overallRisk.toFixed(0)}%`}
          description="Composite risk score"
          colour={overallRisk > 60 ? '#dc2626' : overallRisk > 35 ? '#ea580c' : '#10b981'}
        />
        <RiskSummaryCard
          title="Critical/High Flags"
          value={String(criticalCount + highCount)}
          description={`${criticalCount} critical, ${highCount} high`}
          colour={criticalCount > 0 ? '#dc2626' : highCount > 0 ? '#ea580c' : '#10b981'}
        />
        <RiskSummaryCard
          title="Auditor Risk"
          value={`${(avgAuditScore * 100).toFixed(0)}%`}
          description={`${auditor_comments.length} observations`}
          colour={avgAuditScore > 0.6 ? '#dc2626' : avgAuditScore > 0.35 ? '#ea580c' : '#10b981'}
        />
        <RiskSummaryCard
          title="RPT Risk"
          value={`${(avgRPTScore * 100).toFixed(0)}%`}
          description={`${top_rpTs.length} transactions flagged`}
          colour={avgRPTScore > 0.6 ? '#dc2626' : avgRPTScore > 0.35 ? '#ea580c' : '#10b981'}
        />
      </div>

      {/* Tabs for each flag type */}
      <Tabs defaultValue="auditor">
        <TabsList className="bg-gray-900 border border-gray-800">
          <TabsTrigger value="auditor" className="data-[state=active]:bg-red-900 data-[state=active]:text-white gap-1.5">
            <Shield className="h-3.5 w-3.5" />
            Auditor
            {auditor_comments.length > 0 && (
              <Badge className="ml-1 bg-red-700 text-white text-xs border-0 h-4 px-1.5">
                {auditor_comments.length}
              </Badge>
            )}
          </TabsTrigger>
          <TabsTrigger value="rpt" className="data-[state=active]:bg-orange-900 data-[state=active]:text-white gap-1.5">
            <Users className="h-3.5 w-3.5" />
            RPTs
            {top_rpTs.length > 0 && (
              <Badge className="ml-1 bg-orange-700 text-white text-xs border-0 h-4 px-1.5">
                {top_rpTs.length}
              </Badge>
            )}
          </TabsTrigger>
          <TabsTrigger value="unusual" className="data-[state=active]:bg-yellow-900 data-[state=active]:text-white gap-1.5">
            <Zap className="h-3.5 w-3.5" />
            Unusual Events
            {unusual_events.length > 0 && (
              <Badge className="ml-1 bg-yellow-700 text-white text-xs border-0 h-4 px-1.5">
                {unusual_events.length}
              </Badge>
            )}
          </TabsTrigger>
        </TabsList>

        {/* Auditor comments */}
        <TabsContent value="auditor" className="mt-4 space-y-3">
          {auditor_comments.length === 0 ? (
            <EmptyState icon={<Shield className="h-8 w-8 text-gray-600" />} message="No auditor observations found" />
          ) : (
            <>
              {/* Sort by severity */}
              {['critical', 'high', 'medium', 'low'].map(sev => {
                const items = auditor_comments.filter(c => c.severity === sev);
                if (!items.length) return null;
                return (
                  <div key={sev}>
                    <h4 className="text-xs font-semibold uppercase tracking-wide text-gray-500 mb-2 flex items-center gap-1.5">
                      <AlertTriangle className="h-3.5 w-3.5" />
                      {sev.charAt(0).toUpperCase() + sev.slice(1)} Severity ({items.length})
                    </h4>
                    <div className="space-y-2">
                      {items.map(c => <AuditorCommentCard key={c.id} comment={c} />)}
                    </div>
                  </div>
                );
              })}
            </>
          )}
        </TabsContent>

        {/* RPTs */}
        <TabsContent value="rpt" className="mt-4 space-y-3">
          {top_rpTs.length === 0 ? (
            <EmptyState icon={<Users className="h-8 w-8 text-gray-600" />} message="No RPT red flags found" />
          ) : (
            <div className="space-y-2">
              {top_rpTs
                .sort((a, b) => (b.red_flag_score ?? 0) - (a.red_flag_score ?? 0))
                .map(r => <RPTCard key={r.id} rpt={r} />)
              }
            </div>
          )}
        </TabsContent>

        {/* Unusual events */}
        <TabsContent value="unusual" className="mt-4 space-y-3">
          {unusual_events.length === 0 ? (
            <EmptyState icon={<Zap className="h-8 w-8 text-gray-600" />} message="No unusual events flagged" />
          ) : (
            <div className="space-y-2">
              {unusual_events
                .sort((a, b) => {
                  const rank: Record<string, number> = { critical: 4, high: 3, medium: 2, low: 1 };
                  return (rank[b.severity] ?? 0) - (rank[a.severity] ?? 0);
                })
                .map(e => <UnusualEventCard key={e.id} event={e} />)
              }
            </div>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}

// ── Sub-components ────────────────────────────────────────────
function RiskSummaryCard({ title, value, description, colour }: {
  title: string; value: string; description: string; colour: string;
}) {
  return (
    <Card className="border-gray-800 bg-gray-900">
      <CardContent className="pt-4 pb-3">
        <p className="text-xs text-gray-400 mb-1">{title}</p>
        <p className="text-2xl font-bold" style={{ color: colour }}>{value}</p>
        <p className="text-xs text-gray-500 mt-0.5">{description}</p>
      </CardContent>
    </Card>
  );
}

function AuditorCommentCard({ comment }: { comment: AuditorComment }) {
  const [expanded, setExpanded] = useState(false);
  const cfg = SEVERITY_CONFIG[comment.severity as keyof typeof SEVERITY_CONFIG] ?? SEVERITY_CONFIG.medium;

  return (
    <Card className={`border ${
      comment.severity === 'critical' ? 'border-red-800 bg-red-950/30' :
      comment.severity === 'high'     ? 'border-orange-800 bg-orange-950/30' :
      comment.severity === 'medium'   ? 'border-yellow-800 bg-yellow-950/20' :
                                        'border-gray-700 bg-gray-800/30'
    }`}>
      <CardContent className="p-4">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-start gap-2 flex-1">
            <Shield className={`mt-0.5 h-4 w-4 flex-shrink-0 ${
              comment.severity === 'critical' ? 'text-red-400' :
              comment.severity === 'high'     ? 'text-orange-400' :
              comment.severity === 'medium'   ? 'text-yellow-400' : 'text-blue-400'
            }`} />
            <div className="flex-1">
              <div className="flex flex-wrap items-center gap-2 mb-1">
                <span className="text-sm font-semibold text-white">{comment.title}</span>
                <Badge className={cfg.className}>{cfg.label}</Badge>
                <span className="text-xs text-gray-500">FY{comment.fiscal_year}</span>
                {comment.is_repeat && (
                  <Badge variant="outline" className="text-xs border-red-700 text-red-400">Repeat Issue</Badge>
                )}
              </div>

              <div className="flex items-center gap-2 mb-2">
                <span className="text-xs text-gray-500">{comment.comment_type.replace(/_/g, ' ').toUpperCase()}</span>
                {comment.auditor_firm && (
                  <span className="text-xs text-gray-600">• {comment.auditor_firm}</span>
                )}
              </div>

              {/* Risk meter */}
              <div className="flex items-center gap-2 mb-2">
                <span className="text-xs text-gray-500 w-16">Risk score</span>
                <Progress value={(comment.red_flag_score ?? 0) * 100} className="flex-1 h-1.5 bg-gray-700" />
                <span className="text-xs font-medium text-gray-300">
                  {((comment.red_flag_score ?? 0) * 100).toFixed(0)}%
                </span>
              </div>

              {comment.interpretation && (
                <p className="text-sm text-gray-300">{comment.interpretation}</p>
              )}

              {expanded && (
                <div className="mt-3 rounded-lg bg-gray-900 p-3 border border-gray-700">
                  <p className="text-xs font-semibold text-gray-500 mb-1">Verbatim from audit report:</p>
                  <p className="text-xs text-gray-400 italic leading-relaxed">&ldquo;{comment.raw_text}&rdquo;</p>
                </div>
              )}

              <button
                onClick={() => setExpanded(e => !e)}
                className="mt-2 flex items-center gap-1 text-xs text-indigo-400 hover:text-indigo-300"
              >
                {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                {expanded ? 'Hide' : 'Show'} verbatim text
              </button>
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function RPTCard({ rpt }: { rpt: RelatedPartyTransaction }) {
  const [expanded, setExpanded] = useState(false);
  const risk = rpt.red_flag_score ?? 0;
  const isHighRisk = risk > 0.5;

  return (
    <Card className={`border ${isHighRisk ? 'border-orange-800 bg-orange-950/20' : 'border-gray-700 bg-gray-800/30'}`}>
      <CardContent className="p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex-1">
            <div className="flex flex-wrap items-center gap-2 mb-1">
              <span className="text-sm font-semibold text-white">{rpt.counterparty_name}</span>
              <Badge variant="outline" className="text-xs border-gray-600 text-gray-400 capitalize">
                {rpt.counterparty_type?.replace(/_/g, ' ')}
              </Badge>
              <span className="text-xs text-gray-500">FY{rpt.fiscal_year}</span>
              {rpt.nfra_risk_signal && (
                <Badge className="bg-red-700 text-white border-0 text-xs">NFRA Risk</Badge>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-3 text-xs text-gray-400 mb-2">
              <span className="capitalize">{rpt.transaction_type.replace(/_/g, ' ')}</span>
              {rpt.amount_cr !== undefined && rpt.amount_cr !== null && (
                <span className="font-medium text-white">₹{Number(rpt.amount_cr).toLocaleString('en-IN')} Cr</span>
              )}
              {rpt.is_arm_length === true  && <Badge className="bg-emerald-900 text-emerald-300 text-xs border-0">Arm&apos;s Length ✓</Badge>}
              {rpt.is_arm_length === false && <Badge className="bg-red-900 text-red-300 text-xs border-0">Non-Arm&apos;s Length ⚠</Badge>}
            </div>

            {/* Risk meter */}
            <div className="flex items-center gap-2 mb-2">
              <span className="text-xs text-gray-500 w-16">Risk score</span>
              <Progress value={risk * 100} className="flex-1 h-1.5 bg-gray-700" />
              <span className={`text-xs font-medium ${risk > 0.6 ? 'text-red-400' : risk > 0.35 ? 'text-orange-400' : 'text-gray-300'}`}>
                {(risk * 100).toFixed(0)}%
              </span>
            </div>

            {rpt.red_flags && rpt.red_flags.length > 0 && (
              <div className="flex flex-wrap gap-1 mb-2">
                {rpt.red_flags.map((flag, i) => (
                  <span key={i} className="rounded-full bg-red-900/60 border border-red-800 px-2 py-0.5 text-xs text-red-300">
                    {flag.replace(/_/g, ' ')}
                  </span>
                ))}
              </div>
            )}

            {rpt.interpretation && (
              <p className="text-sm text-gray-300">{rpt.interpretation}</p>
            )}

            {expanded && rpt.transaction_description && (
              <div className="mt-3 rounded-lg bg-gray-900 p-3 border border-gray-700">
                <p className="text-xs text-gray-400">{rpt.transaction_description}</p>
              </div>
            )}

            {rpt.transaction_description && (
              <button
                onClick={() => setExpanded(e => !e)}
                className="mt-2 flex items-center gap-1 text-xs text-indigo-400 hover:text-indigo-300"
              >
                {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                {expanded ? 'Hide' : 'Show'} transaction details
              </button>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function UnusualEventCard({ event }: { event: UnusualEvent }) {
  const cfg = SEVERITY_CONFIG[event.severity as keyof typeof SEVERITY_CONFIG] ?? SEVERITY_CONFIG.medium;

  return (
    <Card className={`border ${
      event.severity === 'critical' ? 'border-red-800 bg-red-950/30' :
      event.severity === 'high'     ? 'border-orange-800 bg-orange-950/30' :
      event.severity === 'medium'   ? 'border-yellow-800 bg-yellow-950/20' :
                                      'border-gray-700 bg-gray-800/30'
    }`}>
      <CardContent className="p-4">
        <div className="flex flex-wrap items-center gap-2 mb-1">
          <span className="text-sm font-semibold text-white">{event.title}</span>
          <Badge className={cfg.className}>{cfg.label}</Badge>
          <Badge variant="outline" className="text-xs border-gray-600 text-gray-400 capitalize">
            {event.event_type.replace(/_/g, ' ')}
          </Badge>
          {event.event_date && (
            <span className="text-xs text-gray-500">
              {new Date(event.event_date).toLocaleDateString('en-IN', { year: 'numeric', month: 'short' })}
            </span>
          )}
        </div>
        <p className="text-sm text-gray-300">{event.description}</p>
        {event.analyst_note && (
          <p className="mt-2 text-xs text-indigo-400 italic">Analyst note: {event.analyst_note}</p>
        )}
      </CardContent>
    </Card>
  );
}

function EmptyState({ icon, message }: { icon: React.ReactNode; message: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-center">
      {icon}
      <p className="mt-3 text-sm text-gray-500">{message}</p>
      <p className="text-xs text-gray-600 mt-1">
        Ingest annual reports and filings to enable automated flag detection.
      </p>
    </div>
  );
}
