// Competitor comparison content for the /compare pages.
// Facts cross-checked against the team's competitive-intelligence workbook and
// public web sources (June 2026). Claims are kept factual and fair — we describe
// what each platform does well and where Intrynsic's approach differs, rather
// than disparaging competitors. Pricing drifts; sources are listed per page.

export type Mark = "full" | "part" | "none";

export interface FeatureRow {
  label: string;
  intrynsic: Mark;
  them: Mark;
  note?: string; // small qualifier shown under the row for the competitor
}

export interface Competitor {
  slug: string;
  name: string;            // display name, e.g. "Screener.in"
  metaTitle: string;       // <title>
  metaDescription: string;
  tagline: string;         // one-line framing of the matchup
  founded: string;
  hq: string;
  bestKnownFor: string;
  theyDoWell: string[];    // fair credit
  intrynsicEdge: string[]; // where Intrynsic differs / leads
  features: FeatureRow[];
  pricingThem: string;
  chooseThemIf: string;
  chooseIntrynsicIf: string;
  verdict: string;
  sources: { label: string; url: string }[];
}

// Shared, defensible feature axes. Per-competitor marks are set below.
const FEATURES = (
  m: Record<string, [Mark, Mark, string?]>
): FeatureRow[] => [
  { label: "Multi-model intrinsic valuation (DCF, DDM, P/E, EV/EBITDA, SOTP…)", intrynsic: "full", them: m.valuation[1], note: m.valuation[2] },
  { label: "Transparent, step-by-step valuation reasoning you can audit", intrynsic: "full", them: m.reasoning[1], note: m.reasoning[2] },
  { label: "Conversational AI research over filings, with source citations", intrynsic: "full", them: m.aichat[1], note: m.aichat[2] },
  { label: "Natural-language stock screener", intrynsic: "full", them: m.screener[1], note: m.screener[2] },
  { label: "10+ years of fundamentals & full statements", intrynsic: "full", them: m.fundamentals[1], note: m.fundamentals[2] },
  { label: "Macro & sector context built in", intrynsic: "full", them: m.macro[1], note: m.macro[2] },
  { label: "Portfolio tracking with valuation overlays", intrynsic: "full", them: m.portfolio[1], note: m.portfolio[2] },
];

export const COMPETITORS: Competitor[] = [
  {
    slug: "screener-in",
    name: "Screener.in",
    metaTitle: "Intrynsic vs Screener.in — the AI-native alternative",
    metaDescription:
      "Screener.in is the gold standard for DIY fundamental data. Intrynsic adds multi-model intrinsic valuation, conversational AI research, and a natural-language screener. Compare them.",
    tagline: "The trusted DIY data tables — vs an AI-native research platform that also values the company for you.",
    founded: "2012",
    hq: "Pune, India",
    bestKnownFor: "Best-in-class fundamental data and a powerful custom query language over 10+ years of financials.",
    theyDoWell: [
      "Deep, trusted 10+ year financial history and statements.",
      "A flexible custom query language for building precise screens.",
      "Clean, fast, and famously affordable for serious DIY investors.",
    ],
    intrynsicEdge: [
      "Computes a full intrinsic value with 10+ models and shows every assumption — Screener gives you the data, not the valuation.",
      "A real conversational AI agent reads annual reports and concalls and answers in plain English with citations; Screener's AI is a paid, per-company document helper.",
      "Screen in plain English instead of learning a query syntax.",
    ],
    features: FEATURES({
      valuation: ["full", "none", "data only — no DCF/IV"],
      reasoning: ["full", "none"],
      aichat: ["full", "part", "Screener AI — paid credits, per company"],
      screener: ["full", "part", "query language, not plain English"],
      fundamentals: ["full", "full", "10–15 yr"],
      macro: ["full", "part", "commodity prices; limited macro"],
      portfolio: ["full", "part", "watchlists; basic"],
    }),
    pricingThem: "Free tier; Active Investor Premium ₹4,999/yr (CSV export, multiple watchlists, higher alert limits, ₹500 AI credits). Data is end-of-day; Android app only.",
    chooseThemIf: "you want the cheapest, fastest way to pull raw fundamental tables and write your own screens.",
    chooseIntrynsicIf: "you want the data and an explained intrinsic value, an AI that reads the filings for you, and plain-English screening.",
    verdict:
      "Screener.in is the gold standard for DIY fundamental data, and it stays great at that. Intrynsic is for investors who also want the valuation done and explained — multi-model fair value, AI research over the documents, and natural-language screening — rather than doing all the interpretation themselves.",
    sources: [
      { label: "Screener Premium", url: "https://www.screener.in/premium/" },
      { label: "Screener AI", url: "https://www.screener.in/ai/" },
    ],
  },
  {
    slug: "tickertape",
    name: "Tickertape",
    metaTitle: "Intrynsic vs Tickertape — deeper valuation & real AI research",
    metaDescription:
      "Tickertape has the cleanest UI for stocks, MFs and ETFs. Intrynsic adds multi-model intrinsic valuation and a conversational AI research agent. See the comparison.",
    tagline: "The best-looking all-in-one retail app — vs a platform built around explained intrinsic value and AI research.",
    founded: "2021",
    hq: "Bengaluru, India",
    bestKnownFor: "A beautiful, beginner-friendly UI covering stocks, mutual funds and ETFs, with the Investment Scorecard and Market Mood Index.",
    theyDoWell: [
      "Arguably the best UI/UX and onboarding in the category.",
      "One app for stocks, mutual funds and ETFs, with broker integration.",
      "The Investment Scorecard and Market Mood Index make a quick read easy.",
    ],
    intrynsicEdge: [
      "A transparent multi-model intrinsic value with editable assumptions — Tickertape's Scorecard is a rating, not a valuation you can audit.",
      "A genuine conversational AI agent over filings; Tickertape's Market Mood Index is sentiment, not document AI.",
      "Deeper history and a plain-English 'why the price differs from value' analysis.",
    ],
    features: FEATURES({
      valuation: ["full", "part", "Scorecard rating, not a DCF/IV"],
      reasoning: ["full", "none"],
      aichat: ["full", "none", "MMI is sentiment, not document AI"],
      screener: ["full", "part", "filter-based (60+ Pro filters)"],
      fundamentals: ["full", "part", "~3–5 yr"],
      macro: ["full", "part", "Market Mood Index"],
      portfolio: ["full", "full", "with broker sync"],
    }),
    pricingThem: "Free tier; Tickertape Pro around ₹249/mo or ₹2,399/yr (unlimited custom screens, 60+ filters, data export, forecasts, ad-free). iOS + Android apps.",
    chooseThemIf: "you want the slickest mobile experience and a single app spanning stocks, mutual funds and ETFs.",
    chooseIntrynsicIf: "you want an actual intrinsic value with the working shown, plus an AI that researches the filings — not just a scorecard.",
    verdict:
      "Tickertape wins on polish and breadth for everyday retail users. Intrynsic is the deeper research layer: it values the business with multiple models, explains the gap to the market price, and lets you interrogate the filings with AI.",
    sources: [
      { label: "Tickertape Pricing", url: "https://www.tickertape.in/pricing" },
      { label: "Tickertape Pro membership", url: "https://help.tickertape.in/support/solutions/articles/82000143099-what-are-the-tickertape-pro-membership-options-" },
    ],
  },
  {
    slug: "trendlyne",
    name: "Trendlyne",
    metaTitle: "Intrynsic vs Trendlyne — conversational AI research vs data depth",
    metaDescription:
      "Trendlyne is the most data-intensive analytics platform with the DVM score and 1,000+ screen parameters. Intrynsic adds explained valuation and a real AI research chat.",
    tagline: "The data-and-alerts powerhouse — vs a calmer, AI-native platform that explains the valuation.",
    founded: "2017",
    hq: "Bengaluru, India",
    bestKnownFor: "The DVM (Durability/Valuation/Momentum) score, 1,000+ screener parameters, real-time alerts, backtesting and broker sync.",
    theyDoWell: [
      "Enormous breadth: 1,000+ screen parameters, F&O data, US markets.",
      "Real-time screener alerts, backtesting, and 7-broker sync.",
      "SEBI-registered, with earnings-call transcripts and analyst data.",
    ],
    intrynsicEdge: [
      "A full, explained intrinsic value across 10+ models — Trendlyne's DVM is a composite score, not a valuation with visible assumptions.",
      "A true conversational AI research agent; Trendlyne's AI turns text into screener filters but has no document chat.",
      "A clean, guided experience instead of a dense, feature-heavy UI.",
    ],
    features: FEATURES({
      valuation: ["full", "part", "DVM score, not an explained IV"],
      reasoning: ["full", "none"],
      aichat: ["full", "part", "NL→screener; no document chat"],
      screener: ["full", "full", "1,000+ params (NL builder)"],
      fundamentals: ["full", "full", "10+ yr"],
      macro: ["full", "full"],
      portfolio: ["full", "full", "broker sync"],
    }),
    pricingThem: "Free (limited); GuruQ around ₹310/mo or ₹2,090/yr; StratQ ₹5,900/yr (15-min alerts, more backtests). iOS + Android.",
    chooseThemIf: "you're a power user who wants maximum data breadth, real-time alerts and backtesting.",
    chooseIntrynsicIf: "you want depth without the clutter — an explained valuation and an AI that actually reads the filings.",
    verdict:
      "Trendlyne is a powerhouse for data-hungry power users. Intrynsic trades raw breadth for clarity: a transparent multi-model valuation, a real AI research agent over documents, and a guided workflow instead of a wall of widgets.",
    sources: [
      { label: "Trendlyne Subscription Plans", url: "https://trendlyne.com/subscription/plans/" },
    ],
  },
  {
    slug: "value-research",
    name: "Value Research",
    metaTitle: "Intrynsic vs Value Research — AI-native stock research",
    metaDescription:
      "Value Research is a trusted, mutual-fund-first platform with quality/growth/valuation scores and an advisory. Intrynsic is an AI-native equity research platform with explained valuation.",
    tagline: "The trusted, fund-first ratings house — vs an AI-native equity research platform.",
    founded: "1990s (three-decade heritage)",
    hq: "New Delhi, India",
    bestKnownFor: "Decades of independent, conflict-free fund and stock ratings — Quality, Growth, Valuation and Momentum scores plus the Stock Advisor service.",
    theyDoWell: [
      "A long, trusted track record of independent, unbiased ratings.",
      "Strong mutual-fund coverage alongside stocks — a one-stop view.",
      "Simple stock scores (Quality/Growth/Valuation/Momentum) and a curated advisory.",
    ],
    intrynsicEdge: [
      "A transparent, model-by-model intrinsic value — Value Research gives 1–10 scores, not an auditable valuation.",
      "A conversational AI agent that reads filings and answers with citations; Value Research has no AI research chat.",
      "A natural-language screener and a 'why the price differs from value' breakdown.",
    ],
    features: FEATURES({
      valuation: ["full", "part", "1–10 valuation score, not an IV"],
      reasoning: ["full", "none"],
      aichat: ["full", "none"],
      screener: ["full", "part", "filters; not plain English"],
      fundamentals: ["full", "full"],
      macro: ["full", "part"],
      portfolio: ["full", "full", "incl. mutual funds"],
    }),
    pricingThem: "Free ratings, screens and scores; premium Stock Advisor is a paid advisory with ready-made model portfolios and recommendations.",
    chooseThemIf: "you want a trusted second opinion across both mutual funds and stocks, or a ready-made advisory portfolio.",
    chooseIntrynsicIf: "you want to see how a stock is valued and why — multiple models, AI research over the filings, and plain-English screening.",
    verdict:
      "Value Research is a trusted, fund-first ratings house with a loyal following. Intrynsic is a stocks-first, AI-native research platform: it shows the full valuation working, researches the documents conversationally, and screens in plain English.",
    sources: [
      { label: "Value Research Online", url: "https://www.valueresearchonline.com/stocks/" },
      { label: "Value Research Stock Advisor", url: "https://www.valueresearchstocks.com/" },
    ],
  },
  {
    slug: "finology-ticker",
    name: "Finology Ticker",
    metaTitle: "Intrynsic vs Finology Ticker — beyond calculators to AI research",
    metaDescription:
      "Finology Ticker is a beginner-friendly, low-cost research tool with valuation calculators and 1,200+ screen parameters. Intrynsic adds multi-model valuation and a real AI research agent.",
    tagline: "The affordable, education-first toolkit — vs a deeper, AI-native valuation and research platform.",
    founded: "2019",
    hq: "Raipur, India",
    bestKnownFor: "Beginner-friendly research at a low all-inclusive price, with valuation calculators, 1,200+ screen parameters and superinvestor portfolios.",
    theyDoWell: [
      "Excellent value — a lot of tools bundled into one low monthly price.",
      "Education-first: bundled courses (Quest) alongside the Ticker tools.",
      "Handy valuation calculators (DCF, book value) and superinvestor tracking.",
    ],
    intrynsicEdge: [
      "A full multi-model valuation engine with reasoning and sensitivity — beyond single-input calculators.",
      "A conversational AI agent over filings with citations; Finology has no document AI chat.",
      "Natural-language screening and a plain-English price-vs-value explanation.",
    ],
    features: FEATURES({
      valuation: ["full", "part", "DCF/BVPS calculators (single-input)"],
      reasoning: ["full", "part", "calculator output, not a full trace"],
      aichat: ["full", "none", "ML price prediction, not document AI"],
      screener: ["full", "part", "1,200+ params (filters)"],
      fundamentals: ["full", "full", "~10 yr"],
      macro: ["full", "part"],
      portfolio: ["full", "part", "paid; limited on free"],
    }),
    pricingThem: "Finology ONE around ₹299/mo (bundles the Ticker tools with Quest courses), inclusive of GST. iOS + Android.",
    chooseThemIf: "you're starting out and want a cheap, all-in-one toolkit with learning content built in.",
    chooseIntrynsicIf: "you want a real valuation engine and an AI that researches the filings, not just calculators and filters.",
    verdict:
      "Finology Ticker is great value for beginners who want calculators plus courses. Intrynsic is the step up in research depth: a transparent multi-model valuation, conversational AI over documents, and natural-language screening.",
    sources: [
      { label: "Finology ONE", url: "https://www.finology.in/one" },
      { label: "Finology Ticker", url: "https://ticker.finology.in/" },
    ],
  },
  {
    slug: "stockinsights-ai",
    name: "StockInsights.ai",
    metaTitle: "Intrynsic vs StockInsights.ai — research platform vs document Q&A",
    metaDescription:
      "StockInsights.ai is an AI document-Q&A tool for filings and transcripts. Intrynsic is a full research platform: valuation, screening, macro and AI research in one.",
    tagline: "A focused AI document-Q&A tool — vs a complete AI-native research platform.",
    founded: "2023",
    hq: "India (online)",
    bestKnownFor: "Generative-AI Q&A over annual reports and earnings-call transcripts, with source citations, across US and Indian markets.",
    theyDoWell: [
      "Solid source-citation transparency on document answers.",
      "Covers both US and Indian filings and transcripts.",
      "A clean, focused tool for reading dense disclosures.",
    ],
    intrynsicEdge: [
      "A complete platform — valuation, screening, macro, portfolio — not just a document chatbot.",
      "Multi-model intrinsic valuation with explained reasoning, which StockInsights doesn't attempt.",
      "Faster, broader research with live data, a natural-language screener and personalised notes.",
    ],
    features: FEATURES({
      valuation: ["full", "none"],
      reasoning: ["full", "none"],
      aichat: ["full", "full", "document Q&A (its core)"],
      screener: ["full", "none"],
      fundamentals: ["full", "part", "from documents only"],
      macro: ["full", "none"],
      portfolio: ["full", "part", "basic tracking"],
    }),
    pricingThem: "Free tier with document Q&A; paid plans for heavier use (US + India coverage).",
    chooseThemIf: "all you want is a focused AI to ask questions of annual reports and transcripts.",
    chooseIntrynsicIf: "you want that document AI plus valuation, screening, macro and portfolio tools in one place.",
    verdict:
      "StockInsights.ai does one thing — AI Q&A over filings — and does it transparently. Intrynsic includes that capability and surrounds it with a full research workflow: multi-model valuation, natural-language screening, macro context and portfolio overlays.",
    sources: [
      { label: "StockInsights.ai", url: "https://www.stockinsights.ai/" },
    ],
  },
  {
    slug: "multibagg-ai",
    name: "Multibagg.ai",
    metaTitle: "Intrynsic vs Multibagg.ai — explained valuation vs AI summaries",
    metaDescription:
      "Multibagg.ai is an AI-first research tool with document indexing and news sentiment. Intrynsic adds a transparent multi-model intrinsic valuation and explained reasoning.",
    tagline: "An AI-first research assistant — vs an AI-native platform that also values the business, transparently.",
    founded: "2023",
    hq: "India (online)",
    bestKnownFor: "An AI-first workflow over 100,000+ indexed filings, with AI chat, news sentiment and an hourly data refresh.",
    theyDoWell: [
      "An AI-first workflow spanning discovery, research and tracking.",
      "Large indexed document base (annual reports, concalls, presentations).",
      "News sentiment and a relatively frequent (hourly) data refresh.",
    ],
    intrynsicEdge: [
      "A proprietary, transparent intrinsic value across 10+ models — Multibagg leans on AI summaries without an auditable valuation engine.",
      "Step-by-step valuation reasoning and a 'why price differs from value' breakdown.",
      "A natural-language screener over 5,000+ names and personalised research notes.",
    ],
    features: FEATURES({
      valuation: ["full", "none", "AI summaries, no proprietary IV"],
      reasoning: ["full", "none"],
      aichat: ["full", "full", "AI chat over documents"],
      screener: ["full", "part", "filter-based"],
      fundamentals: ["full", "part"],
      macro: ["full", "part", "news sentiment"],
      portfolio: ["full", "full"],
    }),
    pricingThem: "Free tier; subscription for fuller access (AI chat, news sentiment, portfolio).",
    chooseThemIf: "you want an AI assistant that summarises filings and news in one flow.",
    chooseIntrynsicIf: "you want that, plus a transparent intrinsic value you can audit and a plain-English read on the price-to-value gap.",
    verdict:
      "Multibagg.ai is a promising AI-first research assistant. Intrynsic shares the AI-research DNA but adds the part that matters most for a buy/sell call — a transparent, multi-model intrinsic value with the reasoning shown.",
    sources: [
      { label: "Multibagg.ai", url: "https://www.multibagg.ai/" },
    ],
  },
];

export function getCompetitor(slug: string): Competitor | undefined {
  return COMPETITORS.find((c) => c.slug === slug);
}
