"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { cn } from "@/lib/utils";

/**
 * Renders LLM/markdown text with proper formatting (bold, lists, GFM tables,
 * code, links) instead of showing raw `**`, `|`, `---` characters. Used
 * everywhere an AI response is displayed.
 */
export function Markdown({ children, className }: { children: string; className?: string }) {
  return (
    <div className={cn("text-sm leading-relaxed space-y-2 break-words", className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          p: ({ children }) => <p className="leading-relaxed">{children}</p>,
          strong: ({ children }) => <strong className="font-semibold text-foreground">{children}</strong>,
          em: ({ children }) => <em className="italic">{children}</em>,
          ul: ({ children }) => <ul className="list-disc pl-5 space-y-1">{children}</ul>,
          ol: ({ children }) => <ol className="list-decimal pl-5 space-y-1">{children}</ol>,
          li: ({ children }) => <li className="leading-relaxed">{children}</li>,
          h1: ({ children }) => <h1 className="text-base font-semibold mt-2">{children}</h1>,
          h2: ({ children }) => <h2 className="text-base font-semibold mt-2">{children}</h2>,
          h3: ({ children }) => <h3 className="text-sm font-semibold mt-2">{children}</h3>,
          a: ({ children, href }) => {
            // Inline citation marker (e.g. [1]) → small superscript chip that
            // scrolls to the answer's numbered source. In-page, not a new tab.
            if (typeof href === "string" && href.startsWith("#cite-")) {
              return (
                <a href={href} className="mx-0.5 inline-flex items-center rounded bg-primary/15 px-1 align-super text-[0.7em] font-semibold leading-none text-primary no-underline hover:bg-primary/30">
                  {children}
                </a>
              );
            }
            return (
              <a href={href} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">
                {children}
              </a>
            );
          },
          code: ({ className: c, children }) => {
            const inline = !String(c || "").includes("language-");
            return inline ? (
              <code className="rounded bg-muted/60 px-1 py-0.5 font-mono text-[0.85em]">{children}</code>
            ) : (
              <code className="block rounded-lg bg-muted/50 p-3 font-mono text-xs overflow-x-auto">{children}</code>
            );
          },
          pre: ({ children }) => <pre className="overflow-x-auto">{children}</pre>,
          blockquote: ({ children }) => (
            <blockquote className="border-l-2 border-border pl-3 text-muted-foreground italic">{children}</blockquote>
          ),
          table: ({ children }) => (
            <div className="overflow-x-auto my-2">
              <table className="w-full text-xs border-collapse">{children}</table>
            </div>
          ),
          thead: ({ children }) => <thead className="bg-secondary/40">{children}</thead>,
          th: ({ children }) => <th className="border border-border/50 px-2 py-1 text-left font-semibold">{children}</th>,
          td: ({ children }) => <td className="border border-border/40 px-2 py-1">{children}</td>,
          hr: () => <hr className="border-border/40 my-2" />,
        }}
      >
        {children || ""}
      </ReactMarkdown>
    </div>
  );
}
