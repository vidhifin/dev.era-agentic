"use client";

import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import {
  Command,
  CommandInput,
  CommandList,
  CommandEmpty,
  CommandItem,
} from "@/components/ui/command";

type Sym = { symbol: string; name: string };

// Fetch the full NSE symbol list ONCE per page load, shared across every picker.
let _symbolsPromise: Promise<Sym[]> | null = null;
function loadSymbols(): Promise<Sym[]> {
  if (!_symbolsPromise) {
    const API = process.env.NEXT_PUBLIC_API_URL || "";
    _symbolsPromise = fetch(`${API}/api/symbols`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : []))
      .catch(() => []);
  }
  return _symbolsPromise;
}

/**
 * Keyboard-navigable, select-only stock picker (cmdk).
 * Type to filter; ↑/↓ to move; Enter to pick the highlighted match. No free-text
 * submit — `onSelect` only ever fires with a real NSE symbol.
 */
export function SymbolSearch({
  onSelect,
  placeholder = "Search NSE/BSE stock…",
  autoFocus = false,
  clearOnSelect = true,
  className,
  inputClassName,
}: {
  onSelect: (symbol: string) => void;
  placeholder?: string;
  autoFocus?: boolean;
  clearOnSelect?: boolean;
  className?: string;
  inputClassName?: string;
}) {
  const [all, setAll] = useState<Sym[]>([]);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => { loadSymbols().then(setAll); }, []);

  // Close the dropdown on an outside click.
  useEffect(() => {
    function onDoc(e: MouseEvent) {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  const query = q.trim().toUpperCase();
  // Relevance score: ticker SYMBOL matches rank above company-name matches,
  // with exact > prefix > substring. (Fixes "RELIANCE" surfacing BANKBEES —
  // a Reliance Mutual Fund — above RELIANCE itself.)
  function score(s: Sym): number {
    const sym = (s.symbol || "").toUpperCase();
    const name = (s.name || "").toUpperCase();
    if (sym === query) return 0;
    if (sym.startsWith(query)) return 1;
    if (sym.includes(query)) return 2;
    if (name.startsWith(query)) return 3;
    if (name.includes(query)) return 4;
    return 99;
  }
  const hits = query
    ? all
        .map((s) => ({ s, sc: score(s) }))
        .filter((x) => x.sc < 99)
        .sort((a, b) => a.sc - b.sc || a.s.symbol.localeCompare(b.s.symbol))
        .slice(0, 20)
        .map((x) => x.s)
    : [];

  function pick(sym: string) {
    onSelect(sym);
    if (clearOnSelect) setQ("");
    setOpen(false);
  }

  return (
    <div ref={wrapRef} className={cn("relative", className)}>
      {/* shouldFilter=false → we filter ourselves; cmdk still handles ↑/↓/Enter
          highlight + select over the rendered items. */}
      <Command shouldFilter={false} className="overflow-visible bg-transparent">
        <CommandInput
          value={q}
          onValueChange={(v) => { setQ(v); setOpen(true); }}
          onFocus={() => setOpen(true)}
          placeholder={placeholder}
          autoFocus={autoFocus}
          className={cn("h-10", inputClassName)}
        />
        {open && query && (
          <CommandList className="absolute left-0 right-0 top-full z-50 mt-1 max-h-72 overflow-y-auto rounded-xl border border-border/60 bg-popover shadow-float">
            <CommandEmpty>No matching stock.</CommandEmpty>
            {hits.map((s) => (
              <CommandItem
                key={s.symbol}
                value={`${s.symbol} ${s.name}`}
                onSelect={() => pick(s.symbol)}
                // cmdk's onSelect is unreliable on mouse-click when shouldFilter=false;
                // fire on mousedown too. preventDefault keeps input focus so the
                // outside-click handler doesn't close the list before this runs.
                onMouseDown={(e) => { e.preventDefault(); pick(s.symbol); }}
                className="group flex items-center gap-2 cursor-pointer"
              >
                <span className="font-medium">{s.symbol}</span>
                <span className="truncate text-xs text-muted-foreground group-data-[selected=true]:text-accent-foreground/80">
                  {s.name}
                </span>
              </CommandItem>
            ))}
          </CommandList>
        )}
      </Command>
    </div>
  );
}
