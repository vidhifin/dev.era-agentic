"use client";

import { useEffect, useState } from "react";
import { X } from "lucide-react";

/**
 * Site-wide SEBI / informational disclaimer bar pinned to the bottom of every
 * page. Dismissible; the choice is remembered in localStorage so it doesn't
 * nag on every navigation. Mounted once in the root layout.
 */
const KEY = "intrynsic_disclaimer_dismissed";

export function DisclaimerBar() {
  // Start hidden so there's no flash before we can read localStorage on the client.
  const [hidden, setHidden] = useState(true);

  useEffect(() => {
    try {
      setHidden(localStorage.getItem(KEY) === "1");
    } catch {
      setHidden(false);
    }
  }, []);

  if (hidden) return null;

  const dismiss = () => {
    try { localStorage.setItem(KEY, "1"); } catch {}
    setHidden(true);
  };

  return (
    <div className="fixed inset-x-0 bottom-0 z-[60] border-t border-border/60 bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/85">
      <div className="mx-auto flex max-w-screen-2xl items-start gap-3 px-4 py-2.5 text-[11px] leading-snug text-muted-foreground">
        <span className="mt-px shrink-0 font-mono text-[10px] font-semibold uppercase tracking-wider text-destructive/80">
          Disclaimer
        </span>
        <p className="flex-1">
          Intrynsic is a research and information platform for educational and informational purposes only.
          It is <strong className="font-semibold">not</strong> a SEBI-registered Research Analyst (RA) or
          Investment Adviser (RIA), and nothing here constitutes investment advice or a recommendation to
          buy, sell, or hold any security. Please consult a SEBI-registered investment adviser before making
          any investment decision. Investments are subject to market risks; past performance is not indicative
          of future results.{" "}
          <a href="/terms" className="underline underline-offset-2 hover:text-foreground transition-colors">
            Read full disclaimer
          </a>.
        </p>
        <button
          onClick={dismiss}
          aria-label="Dismiss disclaimer"
          className="shrink-0 rounded p-1 text-muted-foreground hover:bg-muted/50 hover:text-foreground transition-colors"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}
