import { useEffect, useRef, useState } from "react";

/**
 * Animate a number from 0 → target on mount / whenever target changes.
 * GPU-free (just state updates over a few hundred ms via requestAnimationFrame),
 * and respects prefers-reduced-motion (jumps straight to the value).
 */
export function useCountUp(target: number, durationMs = 700): number {
  const [val, setVal] = useState(0);
  const fromRef = useRef(0);

  useEffect(() => {
    if (!Number.isFinite(target)) { setVal(target); return; }
    if (typeof window !== "undefined" &&
        window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setVal(target); return;
    }
    const from = fromRef.current;
    let start: number | null = null;
    let raf = 0;
    const tick = (t: number) => {
      if (start === null) start = t;
      const p = Math.min(1, (t - start) / durationMs);
      const eased = 1 - Math.pow(1 - p, 3);          // easeOutCubic
      setVal(from + (target - from) * eased);
      if (p < 1) raf = requestAnimationFrame(tick);
      else { setVal(target); fromRef.current = target; }
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, durationMs]);

  return val;
}
