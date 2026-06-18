// Guest ("sign-up-less") mode helpers.
//
// A guest is someone using the product without an account. We mark this with a
// localStorage flag so (a) the API client doesn't bounce them to /login on a
// user-scoped 401, (b) we can show a "sign up to save" banner, and (c) we can
// softly meter the heavier AI features and nudge a free signup at the limit.
//
// This is a UX meter, not a security control — the real gate for saved data is
// the server session. Heavier server-side cost protection can be layered later.

const FLAG = "era_guest";

// Daily free allowance for guests on the costlier AI features.
export const GUEST_LIMITS: Record<string, number> = {
  ai_research: 5, // AI research chat messages / day
};

export function isGuest(): boolean {
  if (typeof window === "undefined") return false;
  try { return localStorage.getItem(FLAG) === "1"; } catch { return false; }
}

export function enterGuest(): void {
  try { localStorage.setItem(FLAG, "1"); } catch { /* ignore */ }
}

export function exitGuest(): void {
  try {
    localStorage.removeItem(FLAG);
    // also clear any meter counters
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const k = localStorage.key(i);
      if (k && k.startsWith("era_guest_use_")) localStorage.removeItem(k);
    }
  } catch { /* ignore */ }
}

function meterKey(feature: string): string {
  const today = new Date().toISOString().slice(0, 10);
  return `era_guest_use_${feature}_${today}`;
}

export function guestUsed(feature: string): number {
  if (typeof window === "undefined") return 0;
  try { return parseInt(localStorage.getItem(meterKey(feature)) || "0", 10) || 0; } catch { return 0; }
}

export function guestRemaining(feature: string): number {
  const limit = GUEST_LIMITS[feature] ?? Infinity;
  return Math.max(0, limit - guestUsed(feature));
}

// Returns true if the action is allowed (and records one use); false if the
// guest is over their daily limit and should be prompted to sign up. Logged-in
// users are always allowed.
export function consumeGuestQuota(feature: string): boolean {
  if (!isGuest()) return true;
  const limit = GUEST_LIMITS[feature] ?? Infinity;
  const used = guestUsed(feature);
  if (used >= limit) return false;
  try { localStorage.setItem(meterKey(feature), String(used + 1)); } catch { /* ignore */ }
  return true;
}
