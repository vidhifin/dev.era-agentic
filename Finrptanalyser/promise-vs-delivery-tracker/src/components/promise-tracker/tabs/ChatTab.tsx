'use client';

// ============================================================
// Chat Tab — RAG-powered Q&A with source citations
// ============================================================
import { useState, useRef, useEffect } from 'react';
import { Button }   from '@/components/ui/button';
import { Input }    from '@/components/ui/input';
import { Badge }    from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { ScrollArea } from '@/components/ui/scroll-area';
import {
  Send, Bot, User, FileText, Loader2,
  ChevronDown, ChevronUp, ExternalLink, Sparkles
} from 'lucide-react';
import type { ChatMessage, SourceReference } from '@/lib/promise-tracker/types';

// ── Suggested queries ─────────────────────────────────────────
const SUGGESTED_QUERIES = [
  'What did management promise on revenue growth last quarter?',
  'Show auditor comments and qualifications for last 2 years',
  'What RPT transactions raise red flags?',
  'Did management deliver on EBITDA margin guidance?',
  'Any suspicious transactions or unusual events?',
  'What is the overall guidance hit rate for last 8 quarters?',
  'Show me capital allocation promises and actual capex spent',
  'What did CFO say about debt reduction plans?',
];

interface ChatTabProps {
  symbol: string;
  companyName?: string;
}

interface UIMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  sources?: SourceReference[];
  loading?: boolean;
}

export function ChatTab({ symbol, companyName }: ChatTabProps) {
  const [messages, setMessages]     = useState<UIMessage[]>([]);
  const [input, setInput]           = useState('');
  const [sessionId, setSessionId]   = useState<string | undefined>();
  const [isLoading, setIsLoading]   = useState(false);
  const [expandedSources, setExpandedSources] = useState<Set<string>>(new Set());
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef  = useRef<HTMLInputElement>(null);

  // Scroll to bottom on new messages
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // Reset on symbol change
  useEffect(() => {
    setMessages([]);
    setSessionId(undefined);
  }, [symbol]);

  const sendMessage = async (text?: string) => {
    const query = (text ?? input).trim();
    if (!query || isLoading) return;

    setInput('');
    const userMsg: UIMessage = {
      id:      `u-${Date.now()}`,
      role:    'user',
      content: query,
    };
    const loadingMsg: UIMessage = {
      id:      `a-${Date.now()}`,
      role:    'assistant',
      content: '',
      loading: true,
    };

    setMessages(prev => [...prev, userMsg, loadingMsg]);
    setIsLoading(true);

    try {
      const res = await fetch('/api/promise-tracker/chat', {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({
          message:          query,
          session_id:       sessionId,
          company_symbol:   symbol,
        }),
      });

      if (!res.ok) throw new Error('Request failed');
      const data = await res.json();

      setSessionId(data.session_id);
      setMessages(prev =>
        prev.map(m =>
          m.id === loadingMsg.id
            ? { ...m, content: data.answer, sources: data.sources, loading: false }
            : m
        )
      );
    } catch {
      setMessages(prev =>
        prev.map(m =>
          m.id === loadingMsg.id
            ? { ...m, content: '⚠ Error getting response. Please try again.', loading: false }
            : m
        )
      );
    } finally {
      setIsLoading(false);
      inputRef.current?.focus();
    }
  };

  const toggleSources = (msgId: string) => {
    setExpandedSources(prev => {
      const next = new Set(prev);
      next.has(msgId) ? next.delete(msgId) : next.add(msgId);
      return next;
    });
  };

  const docTypeBadge: Record<string, { label: string; colour: string }> = {
    earnings_call:  { label: 'Earnings Call', colour: 'bg-blue-900 text-blue-300' },
    press_release:  { label: 'Press Release', colour: 'bg-indigo-900 text-indigo-300' },
    annual_report:  { label: 'Annual Report', colour: 'bg-purple-900 text-purple-300' },
    investor_ppt:   { label: 'Investor PPT', colour: 'bg-violet-900 text-violet-300' },
    mda:            { label: 'MD&A', colour: 'bg-emerald-900 text-emerald-300' },
    bse_filing:     { label: 'BSE Filing', colour: 'bg-amber-900 text-amber-300' },
    nse_filing:     { label: 'NSE Filing', colour: 'bg-orange-900 text-orange-300' },
    other:          { label: 'Other', colour: 'bg-gray-700 text-gray-300' },
  };

  return (
    <div className="flex h-[75vh] flex-col rounded-2xl border border-gray-800 bg-gray-900 overflow-hidden">
      {/* Header */}
      <div className="flex items-center gap-3 border-b border-gray-800 px-4 py-3">
        <div className="flex h-8 w-8 items-center justify-center rounded-full bg-indigo-700">
          <Bot className="h-4 w-4 text-white" />
        </div>
        <div>
          <p className="text-sm font-semibold">
            {companyName ? `${companyName} Analyst` : 'Promise vs Delivery AI Analyst'}
          </p>
          <p className="text-xs text-gray-400">
            Ask about management promises, delivery track record, governance risks
          </p>
        </div>
        <div className="ml-auto">
          <Badge className="bg-emerald-900 text-emerald-400 border-0">
            <span className="mr-1 inline-block h-2 w-2 rounded-full bg-emerald-400" />
            RAG + Claude Opus
          </Badge>
        </div>
      </div>

      {/* Messages */}
      <ScrollArea className="flex-1 px-4 py-4">
        {messages.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-12">
            <Sparkles className="mb-3 h-10 w-10 text-indigo-500" />
            <p className="mb-6 text-sm text-gray-400 text-center max-w-md">
              Ask me anything about {companyName ?? symbol}&apos;s management promises,
              delivery record, auditor observations, related party transactions, or governance risks.
            </p>
            <div className="grid gap-2 sm:grid-cols-2">
              {SUGGESTED_QUERIES.map((q, i) => (
                <button
                  key={i}
                  onClick={() => sendMessage(q)}
                  className="rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-left text-xs text-gray-300 hover:border-indigo-600 hover:bg-gray-750 transition-colors"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="space-y-4">
            {messages.map(msg => (
              <div key={msg.id} className={`flex gap-3 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                {msg.role === 'assistant' && (
                  <div className="mt-1 flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-full bg-indigo-700">
                    <Bot className="h-3.5 w-3.5 text-white" />
                  </div>
                )}

                <div className={`max-w-[80%] ${msg.role === 'user' ? 'items-end' : 'items-start'} flex flex-col gap-1`}>
                  <div className={`rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                    msg.role === 'user'
                      ? 'bg-indigo-700 text-white rounded-tr-sm'
                      : 'bg-gray-800 text-gray-200 rounded-tl-sm'
                  }`}>
                    {msg.loading ? (
                      <div className="flex items-center gap-2">
                        <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
                        <span className="text-gray-400">Analysing documents…</span>
                      </div>
                    ) : (
                      <div className="whitespace-pre-wrap">{msg.content}</div>
                    )}
                  </div>

                  {/* Sources */}
                  {msg.sources && msg.sources.length > 0 && (
                    <div className="w-full">
                      <button
                        onClick={() => toggleSources(msg.id)}
                        className="flex items-center gap-1 text-xs text-indigo-400 hover:text-indigo-300"
                      >
                        <FileText className="h-3 w-3" />
                        {msg.sources.length} source{msg.sources.length > 1 ? 's' : ''}
                        {expandedSources.has(msg.id)
                          ? <ChevronUp className="h-3 w-3" />
                          : <ChevronDown className="h-3 w-3" />
                        }
                      </button>

                      {expandedSources.has(msg.id) && (
                        <div className="mt-2 space-y-2">
                          {msg.sources.map((src, i) => {
                            const badge = docTypeBadge[src.doc_type] ?? docTypeBadge.other;
                            return (
                              <Card key={i} className="border-gray-700 bg-gray-850">
                                <CardContent className="p-3">
                                  <div className="flex items-start justify-between gap-2 mb-1">
                                    <span className="text-xs font-medium text-gray-200 flex-1">{src.doc_title}</span>
                                    <span className={`rounded-full px-2 py-0.5 text-xs ${badge.colour}`}>
                                      {badge.label}
                                    </span>
                                  </div>
                                  <div className="flex items-center gap-3 text-xs text-gray-500 mb-2">
                                    {src.fiscal_quarter && <span>{src.fiscal_quarter}</span>}
                                    {src.fiscal_year    && <span>{src.fiscal_year}</span>}
                                    {src.page           && <span>p.{src.page}</span>}
                                    {src.similarity     && <span>{(src.similarity * 100).toFixed(0)}% match</span>}
                                  </div>
                                  <p className="text-xs text-gray-400 italic">&ldquo;{src.snippet}&rdquo;</p>
                                </CardContent>
                              </Card>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {msg.role === 'user' && (
                  <div className="mt-1 flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-full bg-gray-700">
                    <User className="h-3.5 w-3.5 text-white" />
                  </div>
                )}
              </div>
            ))}
            <div ref={bottomRef} />
          </div>
        )}
      </ScrollArea>

      {/* Input */}
      <div className="border-t border-gray-800 px-4 py-3">
        <div className="flex gap-2">
          <Input
            ref={inputRef}
            value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && !e.shiftKey && sendMessage()}
            placeholder={`Ask about ${companyName ?? symbol} management promises…`}
            disabled={isLoading}
            className="bg-gray-800 border-gray-700 text-white placeholder:text-gray-500 flex-1"
          />
          <Button
            onClick={() => sendMessage()}
            disabled={isLoading || !input.trim()}
            className="bg-indigo-600 hover:bg-indigo-700"
          >
            {isLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
          </Button>
        </div>
        <p className="mt-1.5 text-xs text-gray-600">
          Sources are retrieved from indexed earnings calls, annual reports, and exchange filings.
        </p>
      </div>
    </div>
  );
}
