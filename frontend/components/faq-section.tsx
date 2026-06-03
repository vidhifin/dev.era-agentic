import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { HelpCircle } from "lucide-react";

export function FAQSection() {
  const faqs = [
    {
      question: "What is ERA?",
      answer: "ERA (Equity Research & Analysis) is a local Indian stock market intelligence platform. It gives you Damodaran-grade intrinsic value estimates — DCF, DDM, EV/EBITDA, P/B, P/E — for all 2,364 NSE-listed companies, backed by price data going back to 1996."
    },
    {
      question: "How is the intrinsic value calculated?",
      answer: "ERA uses an agentic multi-model approach. It first classifies your company (growth, mature, cyclical, financial, etc.), selects the most appropriate valuation models, runs each model step-by-step with a live chain-of-thought, then applies a sanity check and weighted consensus. All inputs are pulled from our financial database covering all NSE-listed companies."
    },
    {
      question: "Where does the data come from?",
      answer: "Price history covers NSE-listed stocks from 1996 to present, updated regularly. Fundamentals (revenue, EPS, cash flows, balance sheet) are sourced from public filings and stored on our servers. All data is kept current and validated for accuracy."
    },
    {
      question: "How often is the data updated?",
      answer: "Price data is updated daily after market close. Fundamental data is refreshed after each quarterly results season. The dashboard shows a banner when price data is more than 3 days stale."
    },
    {
      question: "Is ERA a buy/sell recommendation tool?",
      answer: "No. ERA is a research and analysis tool. The intrinsic value estimates are quantitative models based on historical data and analyst assumptions — they are starting points for your own due diligence, not financial advice. Always do your own research before investing."
    },
    {
      question: "What is the ERA Intelligence tab?",
      answer: "ERA Intelligence is an AI-powered analyst. Once you load a stock, ERA automatically synthesizes price trends, EPS trajectory, sector comparison, shareholding changes, and recent news into a structured equity note — in seconds. You can also ask follow-up questions in the chat."
    },
    {
      question: "Which companies are covered?",
      answer: "All 2,364 NSE-listed equity stocks. Fundamentals are available for ~2,360 companies. A small number of micro-caps and recently listed companies may have limited or no fundamental data."
    }
  ];

  return (
    <div className="mt-12 glass-card rounded-xl p-6 lg:p-8 animate-fade-in-delay-3">
      <div className="flex items-center gap-3 mb-6">
        <div className="p-2 bg-primary/20 rounded-lg">
          <HelpCircle className="h-6 w-6 text-primary" />
        </div>
        <h2 className="text-xl font-bold text-foreground">Frequently Asked Questions</h2>
      </div>
      
      <Accordion type="single" collapsible className="w-full">
        {faqs.map((faq, index) => (
          <AccordionItem key={index} value={`item-${index}`} className="border-border/50">
            <AccordionTrigger className="text-left font-medium text-[15px] hover:text-primary transition-colors">
              {faq.question}
            </AccordionTrigger>
            <AccordionContent className="text-muted-foreground leading-relaxed">
              {faq.answer}
            </AccordionContent>
          </AccordionItem>
        ))}
      </Accordion>
    </div>
  );
}
