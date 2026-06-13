"use client";

/**
 * Global Simple / Pro "view density" mode.
 *
 * Reusable plumbing only — this provider holds the mode, persists it to
 * localStorage, reflects it on <html data-view="…"> (so plain CSS can react),
 * and plays a short gold scan-line flourish on a user-initiated switch
 * (skipped under prefers-reduced-motion).
 *
 * Pages opt in by reading `useViewMode()` — until they do, nothing about their
 * content changes. Default is "pro" so the current dense layouts are unaffected.
 *
 * Usage:
 *   const { mode, isSimple, isPro, setMode, toggle } = useViewMode();
 */

import {
  createContext, useContext, useState, useEffect, useCallback, useRef, type ReactNode,
} from "react";

export type ViewMode = "simple" | "pro";

const STORAGE_KEY = "intrynsic_view_mode";

interface ViewModeContextValue {
  mode: ViewMode;
  isSimple: boolean;
  isPro: boolean;
  setMode: (m: ViewMode) => void;
  toggle: () => void;
}

const ViewModeContext = createContext<ViewModeContextValue | null>(null);

export function ViewModeProvider({
  children,
  defaultMode = "pro",
}: {
  children: ReactNode;
  defaultMode?: ViewMode;
}) {
  const [mode, setModeState] = useState<ViewMode>(defaultMode);
  const [scanning, setScanning] = useState(false);
  const reducedMotion = useRef(false);
  const scanTimer = useRef<number | null>(null);

  // Hydrate from localStorage after mount (avoids SSR/client mismatch) — no
  // scan flourish on this initial load, only on user-initiated switches.
  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === "simple" || saved === "pro") setModeState(saved);
    } catch { /* ignore */ }
    try {
      reducedMotion.current = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    } catch { /* ignore */ }
  }, []);

  // Keep <html data-view> in sync so CSS can target [data-view="simple"].
  useEffect(() => {
    if (typeof document !== "undefined") document.documentElement.dataset.view = mode;
  }, [mode]);

  useEffect(() => () => { if (scanTimer.current) window.clearTimeout(scanTimer.current); }, []);

  const apply = useCallback((next: ViewMode) => {
    setModeState((prev) => {
      if (prev === next) return prev;
      try { localStorage.setItem(STORAGE_KEY, next); } catch { /* ignore */ }
      if (!reducedMotion.current) {
        setScanning(true);
        if (scanTimer.current) window.clearTimeout(scanTimer.current);
        scanTimer.current = window.setTimeout(() => setScanning(false), 620);
      }
      return next;
    });
  }, []);

  const setMode = useCallback((m: ViewMode) => apply(m), [apply]);
  const toggle = useCallback(() => apply(mode === "simple" ? "pro" : "simple"), [apply, mode]);

  return (
    <ViewModeContext.Provider value={{ mode, isSimple: mode === "simple", isPro: mode === "pro", setMode, toggle }}>
      {children}
      <ViewScanOverlay active={scanning} mode={mode} />
    </ViewModeContext.Provider>
  );
}

export function useViewMode(): ViewModeContextValue {
  const ctx = useContext(ViewModeContext);
  if (!ctx) throw new Error("useViewMode must be used within a ViewModeProvider");
  return ctx;
}

// Full-viewport, non-interactive gold scan line shown briefly on switch.
function ViewScanOverlay({ active, mode }: { active: boolean; mode: ViewMode }) {
  if (!active) return null;
  return (
    <div aria-hidden="true" className="intrynsic-view-scan" data-to={mode}>
      <span className="intrynsic-view-scan__line" />
    </div>
  );
}
