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
  // Start at defaultMode on both server and client first render (keeps SSR and
  // hydration identical — no mismatch). The effect below restores the saved mode
  // right after mount, exactly as before; the pre-paint script in layout.tsx has
  // already set <html data-view> so the CSS-driven content shows the right mode
  // with no flash in the meantime.
  const [mode, setModeState] = useState<ViewMode>(defaultMode);
  const [scanning, setScanning] = useState(false);
  const reducedMotion = useRef(false);
  const scanTimer = useRef<number | null>(null);

  // Belt-and-braces: re-read localStorage after mount (in case the inline script
  // was unavailable), and keep this tab in sync if the mode changes in another
  // browser tab/window.
  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if ((saved === "simple" || saved === "pro") && saved !== mode) setModeState(saved);
    } catch { /* ignore */ }
    try {
      reducedMotion.current = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    } catch { /* ignore */ }

    const onStorage = (e: StorageEvent) => {
      if (e.key === STORAGE_KEY && (e.newValue === "simple" || e.newValue === "pro")) {
        setModeState(e.newValue);
      }
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
    // eslint-disable-next-line react-hooks/exhaustive-deps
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
        scanTimer.current = window.setTimeout(() => setScanning(false), 470);
      }
      return next;
    });
  }, []);

  const setMode = useCallback((m: ViewMode) => apply(m), [apply]);
  const toggle = useCallback(() => apply(mode === "simple" ? "pro" : "simple"), [apply, mode]);

  return (
    <ViewModeContext.Provider value={{ mode, isSimple: mode === "simple", isPro: mode === "pro", setMode, toggle }}>
      {children}
      <ViewGlitchOverlay active={scanning} mode={mode} />
    </ViewModeContext.Provider>
  );
}

export function useViewMode(): ViewModeContextValue {
  const ctx = useContext(ViewModeContext);
  if (!ctx) throw new Error("useViewMode must be used within a ViewModeProvider");
  return ctx;
}

// Full-viewport, non-interactive digital-glitch flash shown briefly on switch.
function ViewGlitchOverlay({ active, mode }: { active: boolean; mode: ViewMode }) {
  if (!active) return null;
  return (
    <div aria-hidden="true" className="intrynsic-view-glitch" data-to={mode}>
      <span className="intrynsic-view-glitch__bar" />
    </div>
  );
}
