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
  // Phones (<sm) are locked to Simple — Pro density is desktop/tablet only. We track
  // the viewport and force the *effective* mode to "simple" below 640px, while the
  // user's saved desktop preference (`mode`) is preserved untouched for when they're
  // back on a wide screen.
  const [isPhone, setIsPhone] = useState(false);
  const [scanning, setScanning] = useState(false);
  const reducedMotion = useRef(false);
  const scanTimer = useRef<number | null>(null);

  useEffect(() => {
    let mq: MediaQueryList;
    try {
      mq = window.matchMedia("(max-width: 639.98px)");
    } catch { return; }
    const sync = () => setIsPhone(mq.matches);
    sync();
    mq.addEventListener?.("change", sync);
    return () => mq.removeEventListener?.("change", sync);
  }, []);

  const effectiveMode: ViewMode = isPhone ? "simple" : mode;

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
  // Reflect the *effective* mode (phones forced to simple).
  useEffect(() => {
    if (typeof document !== "undefined") document.documentElement.dataset.view = effectiveMode;
  }, [effectiveMode]);

  useEffect(() => () => { if (scanTimer.current) window.clearTimeout(scanTimer.current); }, []);

  const apply = useCallback((next: ViewMode) => {
    setModeState((prev) => {
      if (prev === next) return prev;
      try { localStorage.setItem(STORAGE_KEY, next); } catch { /* ignore */ }
      if (!reducedMotion.current) {
        setScanning(true);
        if (scanTimer.current) window.clearTimeout(scanTimer.current);
        scanTimer.current = window.setTimeout(() => setScanning(false), 640);
      }
      return next;
    });
  }, []);

  const setMode = useCallback((m: ViewMode) => apply(m), [apply]);
  const toggle = useCallback(() => apply(mode === "simple" ? "pro" : "simple"), [apply, mode]);

  return (
    <ViewModeContext.Provider value={{ mode: effectiveMode, isSimple: effectiveMode === "simple", isPro: effectiveMode === "pro", setMode, toggle }}>
      {children}
      <ViewScanOverlay active={scanning} mode={effectiveMode} />
    </ViewModeContext.Provider>
  );
}

export function useViewMode(): ViewModeContextValue {
  const ctx = useContext(ViewModeContext);
  if (!ctx) throw new Error("useViewMode must be used within a ViewModeProvider");
  return ctx;
}

// Full-viewport, non-interactive gold light bar that sweeps top→bottom on switch.
function ViewScanOverlay({ active, mode }: { active: boolean; mode: ViewMode }) {
  if (!active) return null;
  return (
    <div aria-hidden="true" className="intrynsic-view-scan" data-to={mode}>
      <span className="intrynsic-view-scan__line" />
    </div>
  );
}
