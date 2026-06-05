import {
  GraduationCap,
  Calculator,
  FileText,
  Gauge,
  Layers,
  ScrollText,
  TrendingUp,
  Wallet,
} from "lucide-react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";

// Static educational content — no backend.
const LESSONS: {
  icon: typeof Calculator;
  title: string;
  summary: string;
  body: string;
}[] = [
  {
    icon: Calculator,
    title: "Valuation Basics",
    summary: "Why a great company can still be a bad investment.",
    body: "Valuation answers one question: what is a business worth, independent of today's quoted price? ERA's engine triangulates several models — DCF (discounted future cash flows), EV/EBITDA, P/E and SOTP — into an intrinsic-value range. If the market price sits well below that range the stock looks undervalued; well above it, overvalued. No single model is gospel, so always read the range, not a point estimate.",
  },
  {
    icon: FileText,
    title: "Reading Financial Statements",
    summary: "The three statements every investor must skim.",
    body: "The income statement shows revenue, margins and net profit over a period. The balance sheet is a snapshot of assets, liabilities and equity — watch debt vs. equity. The cash-flow statement reveals whether reported profits actually turn into cash; operating cash flow consistently below net profit is a red flag worth investigating.",
  },
  {
    icon: Gauge,
    title: "What P/E Really Means",
    summary: "Price-to-earnings, and when it lies.",
    body: "P/E = price ÷ earnings per share. It tells you how many years of current earnings you are paying for. A high P/E can mean the market expects fast growth — or simply that earnings are temporarily depressed. Always compare a company's P/E to its own history and to sector peers, never in isolation.",
  },
  {
    icon: TrendingUp,
    title: "Growth vs. Quality",
    summary: "Fast-growing isn't the same as well-run.",
    body: "Growth measures how quickly revenue and profit expand. Quality measures how efficiently capital is deployed — via return ratios like ROE (return on equity) and ROCE (return on capital employed). The best compounders pair durable growth with high return ratios and low debt. Cheap-looking stocks with poor returns are often cheap for a reason.",
  },
  {
    icon: Layers,
    title: "Sectors & Peer Comparison",
    summary: "Context turns a number into a signal.",
    body: "A 12% net margin is excellent for a grocer and mediocre for a software firm. ERA benchmarks each company against sector medians (margins, ROE, FCF-to-PAT) so you can judge a metric against the right yardstick. Use the Macro and Sector views to understand which way the industry wind is blowing before betting on a single name.",
  },
  {
    icon: ScrollText,
    title: "Promise vs. Delivery",
    summary: "Does management do what it says?",
    body: "Each year management makes commitments — revenue targets, capex plans, debt-reduction goals. ERA's Promise Score extracts those forward-looking statements from annual reports and concalls, then checks them against the following year's results. A high delivery rate signals a credible, disciplined management team; a low one is a governance warning.",
  },
  {
    icon: Wallet,
    title: "Free Cash Flow & Capital Allocation",
    summary: "Cash left over is what creates value.",
    body: "Free cash flow (FCF) is operating cash flow minus capital expenditure — the cash a business generates after keeping the lights on. What management does with it (reinvest, pay down debt, dividends, buybacks) is capital allocation, and it compounds returns over decades. Track FCF-to-PAT to confirm reported profits are real and self-funding.",
  },
];

const FAQS: { q: string; a: string }[] = [
  {
    q: "What tickers does ERA support?",
    a: "ERA covers NSE-listed Indian equities. Enter the NSE symbol (for example RELIANCE, HDFCBANK or TCS) in any analysis tool.",
  },
  {
    q: "How accurate is the intrinsic value?",
    a: "Intrinsic value is an estimate built on assumptions about growth, discount rates and terminal value. Treat the output as a range and a starting point for your own research, not a guarantee.",
  },
  {
    q: "Where does the data come from?",
    a: "Fundamentals are sourced from public filings and market data providers. Promise Scores are derived from annual reports and earnings-call transcripts that have been indexed in ERA.",
  },
  {
    q: "Is this investment advice?",
    a: "No. ERA is an analytics and research tool. Nothing here is a recommendation to buy or sell any security. Always do your own diligence or consult a registered advisor.",
  },
];

export function LearningView() {
  return (
    <div className="space-y-8 animate-fade-in">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <GraduationCap className="h-6 w-6 text-primary" />
          Learn ERA
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          Short, plain-English primers on the concepts behind every ERA view.
        </p>
      </div>

      {/* Lesson cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {LESSONS.map((lesson) => {
          const { icon: Icon } = lesson;
          return (
            <Card
              key={lesson.title}
              className="glass-card border-border/50 transition-colors hover:border-primary/40"
            >
              <CardHeader>
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
                    <Icon className="h-5 w-5" />
                  </div>
                  <div className="min-w-0">
                    <CardTitle className="text-base">{lesson.title}</CardTitle>
                    <CardDescription className="mt-0.5">
                      {lesson.summary}
                    </CardDescription>
                  </div>
                </div>
              </CardHeader>
              <CardContent>
                <p className="text-sm text-muted-foreground leading-relaxed">
                  {lesson.body}
                </p>
              </CardContent>
            </Card>
          );
        })}
      </div>

      {/* FAQ accordion */}
      <div className="space-y-4">
        <h2 className="text-lg font-semibold flex items-center gap-2">
          <FileText className="h-5 w-5 text-primary" />
          Frequently Asked Questions
        </h2>
        <div className="glass-card rounded-xl px-6 py-2">
          <Accordion type="single" collapsible className="w-full">
            {FAQS.map((faq, i) => (
              <AccordionItem key={i} value={`faq-${i}`}>
                <AccordionTrigger>{faq.q}</AccordionTrigger>
                <AccordionContent className="text-muted-foreground">
                  {faq.a}
                </AccordionContent>
              </AccordionItem>
            ))}
          </Accordion>
        </div>
      </div>
    </div>
  );
}
