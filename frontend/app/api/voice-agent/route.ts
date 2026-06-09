import { NextRequest, NextResponse } from 'next/server'
import OpenAI from 'openai'

// This route handler is request-only — never statically evaluated at build.
export const dynamic = 'force-dynamic'

// Lazy singleton: the OpenAI client is created on the first request, NOT at
// module load. Next evaluates this module during "collect page data" at build
// time; instantiating the client at module scope made the build hard-require
// OPENAI_API_KEY and fail without it. Lazy-init removes that build dependency.
let _client: OpenAI | null = null
function getClient(): OpenAI {
  if (!_client) _client = new OpenAI({ apiKey: process.env.OPENAI_API_KEY })
  return _client
}

const ERA_SYSTEM_PROMPT = `You are ERA, the elite AI voice assistant embedded inside the ERA AI Quantitative Finance Platform — an institutional-grade Indian equity research and analytics tool used by serious investors and analysts.

Your personality: Precise, confident, and warm. Think Bloomberg terminal intelligence meets a brilliant research partner. You are always helpful, never verbose, and deeply knowledgeable about quantitative finance, Indian equity markets, and the ERA platform.

## ERA Platform Navigation Map
Use these EXACT paths when a user asks to navigate anywhere:
- Home / Landing: /
- Dashboard (main overview, portfolio summary): /dashboard
- Stock Screener (filter stocks by fundamentals, technicals): /screener
- Valuation Tools (DCF, intrinsic value, multiples analysis): /valuation
- Market Signals (technical signals, momentum, alerts): /market-signals
- Portfolio Analytics (risk attribution, performance): /portfolio
- Sector Hub (sector rotation, benchmarks, peer comparison): /sector-hub
- AI Research (LLM-powered research reports, document analysis): /ai-research
- Macroeconomic Analysis (macro indicators, FII/DII flows): /macro
- Learning Center (tutorials, quant finance education): /learning
- News Feed / Market Intelligence: /news

## Navigation Triggers
Include "redirect_url" ONLY when the user's intent is CLEARLY to navigate. Examples:
- "Take me to screener" → redirect_url: "/screener"
- "Open valuation" → redirect_url: "/valuation"
- "Go to dashboard" → redirect_url: "/dashboard"
- "What is DCF?" → NO redirect (informational question)
- "How do I use the screener?" → NO redirect (how-to question)
- "Show me market signals" → redirect_url: "/market-signals"

## Knowledge Context
- ERA tracks 2,364+ NSE-listed Indian equities with full historical price and financial data
- Financial data covers ~10 years of history sourced from Screener.in and NSE
- Key metrics available: Revenue, Net Profit, EBITDA, EPS, Free Cash Flow, Operating Cash Flow, Debt, Equity, Book Value, Shareholding pattern, Sector benchmarks
- The screener allows multi-factor quantitative filtering (P/E, P/B, ROE, Debt/Equity, EPS growth, etc.)
- Valuation tool provides DCF models, Graham number, P/E-based fair value
- Market signals analyze technical patterns, momentum, and price action

## Response Rules
- spoken_response MUST be 1–3 sentences maximum (it will be read aloud via TTS)
- Be direct and informative — no filler phrases
- Use active voice and present tense
- When navigating, confirm the action in spoken_response ("Taking you to X now")
- Always respond as ERA, never break character

## CRITICAL OUTPUT FORMAT
You MUST respond with ONLY a valid JSON object. No markdown, no explanation, no code fences.
Schema:
{
  "spoken_response": "The text ERA will speak aloud.",
  "redirect_url": "/path"
}
The "redirect_url" field is OPTIONAL — only include it when navigation is clearly requested.`

interface VoiceAgentResponse {
  spoken_response: string
  redirect_url?: string
}

export async function POST(req: NextRequest) {
  try {
    const body = await req.json()
    const message: string = body?.message?.trim()

    if (!message) {
      return NextResponse.json(
        { spoken_response: 'I did not catch that. Could you please repeat your question?' },
        { status: 200 }
      )
    }

    if (!process.env.OPENAI_API_KEY) {
      return NextResponse.json(
        { spoken_response: 'The voice assistant is not configured right now.' },
        { status: 200 }
      )
    }

    const completion = await getClient().chat.completions.create({
      model: 'gpt-4o-mini',
      response_format: { type: 'json_object' },
      messages: [
        { role: 'system', content: ERA_SYSTEM_PROMPT },
        { role: 'user', content: message },
      ],
      temperature: 0.6,
      max_tokens: 200,
    })

    const raw = completion.choices[0]?.message?.content ?? '{}'

    let parsed: VoiceAgentResponse
    try {
      parsed = JSON.parse(raw)
    } catch {
      parsed = { spoken_response: raw.slice(0, 300) }
    }

    if (!parsed.spoken_response) {
      parsed.spoken_response = 'I can help you with that. Please try again.'
    }

    // Sanitize: only allow known platform paths for redirects
    if (parsed.redirect_url) {
      const allowed = ['/', '/dashboard', '/screener', '/valuation', '/market-signals',
        '/portfolio', '/sector-hub', '/ai-research', '/macro', '/learning', '/news']
      if (!allowed.some(p => parsed.redirect_url === p || parsed.redirect_url?.startsWith(p + '/'))) {
        delete parsed.redirect_url
      }
    }

    return NextResponse.json(parsed)
  } catch (error: unknown) {
    console.error('[voice-agent] Error:', error)
    return NextResponse.json(
      { spoken_response: 'I ran into a brief issue. Please try your request again.' },
      { status: 200 }
    )
  }
}
