"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { X } from "lucide-react";
import { isGuest, exitGuest } from "@/lib/guest";

// Slim top bar shown to guests (sign-up-less users). Only rendered on the in-app
// research pages — the marketing/auth pages use a fixed nav the banner would
// overlap, and already have Sign-in / Create-account CTAs. Self-hides for
// logged-in users and after dismissal. Rendered once in the root layout.
const DISMISS_KEY = "era_guest_banner_dismissed";
const APP_ROUTES = [
  "/dashboard", "/valuation", "/screener", "/macro", "/ai-research",
  "/reports", "/signals", "/watchlist", "/broker", "/financials",
  "/recommendations", "/sectors", "/news", "/learn",
];

export function GuestBanner() {
  const pathname = usePathname();
  const onApp = APP_ROUTES.some((r) => pathname === r || pathname.startsWith(r + "/"));
  const [show, setShow] = useState(false);

  useEffect(() => {
    if (!onApp) { setShow(false); return; }
    if (!isGuest()) return;
    try { if (sessionStorage.getItem(DISMISS_KEY) === "1") return; } catch { /* ignore */ }
    let active = true;
    // If they're actually logged in, drop the guest flag and stay hidden.
    fetch("/api/auth/me", { credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .then((u) => {
        if (!active) return;
        if (u && (u.email || u.id || u.user)) { exitGuest(); return; }
        setShow(true);
      })
      .catch(() => { if (active) setShow(true); });
    return () => { active = false; };
  }, [onApp]);

  if (!show) return null;

  const dismiss = () => {
    try { sessionStorage.setItem(DISMISS_KEY, "1"); } catch { /* ignore */ }
    setShow(false);
  };

  return (
    <div className="relative z-[70] flex items-center justify-center gap-3 border-b border-primary/20 bg-primary/10 px-4 py-2 text-center text-[13px] text-foreground">
      <span className="text-foreground/80">
        You&apos;re exploring as a guest — <span className="font-medium text-foreground">sign up free</span> to save your watchlist, portfolio and research.
      </span>
      <Link
        href="/signup"
        className="shrink-0 rounded-full bg-primary px-3 py-1 text-xs font-semibold text-primary-foreground transition-transform hover:-translate-y-0.5"
      >
        Sign up free
      </Link>
      <button
        onClick={dismiss}
        aria-label="Dismiss"
        className="absolute right-3 rounded p-1 text-muted-foreground hover:bg-foreground/10 hover:text-foreground"
      >
        <X className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}
