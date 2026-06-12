"use client";

import { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import Script from "next/script";
import { ThemeToggle } from "@/components/theme-toggle";
import { startAuthentication } from "@simplewebauthn/browser";
import { safeJson, friendlyMessage, toUserMessage } from "@/lib/http";
import { TestimonialReel } from "@/components/testimonial-reel";

// Normalize an Indian mobile number to +91XXXXXXXXXX.
// - "+91…" is accepted as-is (user controls the country code)
// - "9972139318" → "+919972139318"  (auto-prepend once 10 digits are in)
// - "09972139318" → "+919972139318" (drop the national 0 prefix)
// - "919972139318" → "+919972139318"
// While fewer than 10 digits are typed, the raw digits are kept so typing isn't disrupted.
function normalizeIndianPhone(raw: string): string {
  const hadPlus = raw.trimStart().startsWith("+");
  let d = raw.replace(/\D/g, "");           // digits only
  if (hadPlus) return "+" + d;              // user is entering the country code themselves
  d = d.replace(/^0+/, "");                 // strip national 0 prefix / leading zeros
  if (d.startsWith("91") && d.length === 12) return "+" + d;
  if (d.length > 10) return "+91" + d.slice(-10);
  if (d.length === 10) return "+91" + d;
  return d;                                 // still typing — leave as plain digits
}

// Where to send the user after login: honor ?next= but only for internal paths
// (guards against open-redirect); default to the dashboard.
function safeNext(): string {
  if (typeof window === "undefined") return "/dashboard";
  const n = new URLSearchParams(window.location.search).get("next");
  return n && n.startsWith("/") && !n.startsWith("//") ? n : "/dashboard";
}

/* ─────────────────────────────────────────────
   ANIMATED CANVAS — Institutional Chart Grid
───────────────────────────────────────────── */
function MarketCanvas() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const resize = () => {
      canvas.width = canvas.offsetWidth * window.devicePixelRatio;
      canvas.height = canvas.offsetHeight * window.devicePixelRatio;
      ctx.scale(window.devicePixelRatio, window.devicePixelRatio);
    };
    resize();
    window.addEventListener("resize", resize);

    // Generate two line series
    const genSeries = (start: number, volatility: number, len: number) => {
      const pts: number[] = [start];
      for (let i = 1; i < len; i++) {
        pts.push(pts[i - 1] + (Math.random() - 0.47) * volatility);
      }
      return pts;
    };

    const W = () => canvas.offsetWidth;
    const H = () => canvas.offsetHeight;

    const series1 = genSeries(120, 6, 80);
    const series2 = genSeries(180, 9, 80);

    let frame = 0;

    const draw = () => {
      const w = W(), h = H();
      ctx.clearRect(0, 0, w, h);

      // Edge-fade vignette colour follows the active theme so it blends into
      // the page background in both light and dark mode.
      const isDark = document.documentElement.classList.contains("dark");
      const edge = (a: number) => (isDark ? `rgba(9,10,14,${a})` : `rgba(255,255,255,${a})`);

      // ── subtle grid (warm gold glow in dark, faint graph-paper ink in light) ──
      ctx.strokeStyle = isDark ? "rgba(180,160,100,0.035)" : "rgba(9,16,14,0.04)";
      ctx.lineWidth = 1;
      for (let y = 0; y < h; y += 40) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
      }
      for (let x = 0; x < w; x += 60) {
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
      }

      const drawLine = (
        pts: number[],
        colorStart: string,
        colorEnd: string,
        fillColor: string,
        offset: number
      ) => {
        const min = Math.min(...pts), max = Math.max(...pts);
        const range = max - min || 1;
        const padT = h * 0.1, padB = h * 0.15;
        const toY = (v: number) => padT + ((max - v) / range) * (h - padT - padB);
        const step = w / (pts.length - 1);
        const shift = (frame * 0.4 + offset) % (step * pts.length);

        ctx.save();

        // fill
        ctx.beginPath();
        ctx.moveTo(-shift, h);
        pts.forEach((v, i) => {
          const x = i * step - shift;
          i === 0 ? ctx.lineTo(x, toY(v)) : ctx.lineTo(x, toY(v));
        });
        ctx.lineTo((pts.length - 1) * step - shift, h);
        ctx.closePath();
        const grad = ctx.createLinearGradient(0, 0, 0, h);
        grad.addColorStop(0, fillColor);
        grad.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = grad;
        ctx.fill();

        // line
        const lineGrad = ctx.createLinearGradient(0, 0, w, 0);
        lineGrad.addColorStop(0, colorStart);
        lineGrad.addColorStop(1, colorEnd);
        ctx.beginPath();
        pts.forEach((v, i) => {
          const x = i * step - shift;
          i === 0 ? ctx.moveTo(x, toY(v)) : ctx.lineTo(x, toY(v));
        });
        ctx.strokeStyle = lineGrad;
        ctx.lineWidth = 1.5;
        ctx.stroke();
        ctx.restore();
      };

      // Neon glow in dark mode; delicate ink/graphite strokes on paper in light mode.
      if (isDark) {
        drawLine(series1, "oklch(0.80 0.155 82 / 0.0)", "oklch(0.80 0.155 82 / 0.6)", "oklch(0.80 0.155 82 / 0.04)", 0);
        drawLine(series2, "rgba(150,180,220,0.0)", "rgba(150,180,220,0.5)", "rgba(150,180,220,0.03)", 120);
      } else {
        drawLine(series1, "rgba(150,120,40,0)", "rgba(150,120,40,0.40)", "rgba(150,120,40,0.05)", 0);
        drawLine(series2, "rgba(55,65,81,0)", "rgba(55,65,81,0.32)", "rgba(55,65,81,0.04)", 120);
      }

      // fade edges
      const lGrad = ctx.createLinearGradient(0, 0, w * 0.25, 0);
      lGrad.addColorStop(0, edge(1));
      lGrad.addColorStop(1, edge(0));
      ctx.fillStyle = lGrad; ctx.fillRect(0, 0, w * 0.25, h);

      const rGrad = ctx.createLinearGradient(w * 0.75, 0, w, 0);
      rGrad.addColorStop(0, edge(0));
      rGrad.addColorStop(1, edge(1));
      ctx.fillStyle = rGrad; ctx.fillRect(w * 0.75, 0, w * 0.25, h);

      const bGrad = ctx.createLinearGradient(0, h * 0.7, 0, h);
      bGrad.addColorStop(0, edge(0));
      bGrad.addColorStop(1, edge(1));
      ctx.fillStyle = bGrad; ctx.fillRect(0, h * 0.7, w, h * 0.3);

      frame++;
      requestAnimationFrame(draw);
    };

    const raf = requestAnimationFrame(draw);
    return () => { cancelAnimationFrame(raf); window.removeEventListener("resize", resize); };
  }, []);

  return <canvas ref={ref} style={{ position: "absolute", inset: 0, width: "100%", height: "100%", opacity: 0.9 }} />;
}

/* ─────────────────────────────────────────────
   TICKER
───────────────────────────────────────────── */
const TICKS = [
  { s: "RELIANCE", v: "2,847.30", c: "+1.24%", up: true },
  { s: "TCS", v: "3,921.15", c: "+0.87%", up: true },
  { s: "HDFC BANK", v: "1,654.80", c: "−0.42%", up: false },
  { s: "NIFTY 50", v: "21,894.55", c: "+0.76%", up: true },
  { s: "INFY", v: "1,423.65", c: "+2.11%", up: true },
  { s: "SENSEX", v: "72,500.12", c: "+0.94%", up: true },
  { s: "BAJFINANCE", v: "6,832.40", c: "+0.63%", up: true },
  { s: "WIPRO", v: "452.90", c: "−0.18%", up: false },
];

function Ticker() {
  return (
    <div style={{ overflow: "hidden", borderBottom: "1px solid oklch(0.80 0.155 82 / 0.1)", background: "var(--background)" }}>
      <div style={{ display: "flex", animation: "ticker 35s linear infinite", whiteSpace: "nowrap", padding: "7px 0" }}>
        {[...TICKS, ...TICKS, ...TICKS].map((t, i) => (
          <span key={i} style={{ display: "inline-flex", alignItems: "center", gap: "10px", padding: "0 28px", fontFamily: "'DM Mono', monospace", fontSize: "11px", letterSpacing: "0.06em" }}>
            <span style={{ color: "oklch(0.80 0.155 82)", fontWeight: 600 }}>{t.s}</span>
            <span style={{ color: "var(--muted-foreground)" }}>{t.v}</span>
            <span style={{ color: t.up ? "#6ea87e" : "#b86b6b" }}>{t.c}</span>
            <span style={{ color: "var(--border)" }}>|</span>
          </span>
        ))}
      </div>
    </div>
  );
}

/* ─────────────────────────────────────────────
   LEFT PANEL — Showcase
───────────────────────────────────────────── */
function ShowcasePanel() {
  const stats = [
    { label: "Stocks Covered", value: "5,000+", sub: "NSE & BSE equities" },
    { label: "Fundamentals", value: "10-Yr", sub: "Filings & financials" },
    { label: "Valuation Models", value: "10+", sub: "DCF · DDM · EV/EBITDA · P/B…" },
  ];

  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", justifyContent: "center", padding: "60px 40px", position: "relative", zIndex: 2 }}>
      {/* Top badge */}
      <div style={{ display: "inline-flex", alignItems: "center", gap: "8px", marginBottom: "32px" }}>
        <div style={{ width: "6px", height: "6px", borderRadius: "50%", background: "#6ea87e", animation: "pulse 2s ease-in-out infinite" }} />
        <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "11px", color: "#6ea87e", letterSpacing: "0.2em", textTransform: "uppercase" }}>Live Markets Open</span>
      </div>

      {/* Brand */}
      <div style={{ display: "flex", alignItems: "center", gap: "14px", marginBottom: "48px" }}>
        <div style={{ width: "44px", height: "44px", borderRadius: "10px", background: "linear-gradient(135deg, oklch(0.80 0.155 82) 0%, oklch(0.70 0.15 82) 100%)", display: "flex", alignItems: "center", justifyContent: "center" }}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
            <path d="M7 5h10M7 19h10M12 5v14" stroke="var(--primary-foreground)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"/>
          </svg>
        </div>
        <div>
          <div style={{ fontFamily: "'Playfair Display', serif", fontSize: "22px", fontWeight: 700, color: "var(--foreground)", letterSpacing: "0.02em" }}>Intrynsic</div>
          <div style={{ fontFamily: "'DM Mono', monospace", fontSize: "9px", color: "var(--muted-foreground)", letterSpacing: "0.3em", textTransform: "uppercase", marginTop: "2px" }}>Institutional Grade</div>
        </div>
      </div>

      {/* Headline */}
      <div style={{ marginBottom: "52px" }}>
        <h1 style={{ fontFamily: "'Playfair Display', serif", fontSize: "52px", fontWeight: 700, lineHeight: 1.05, letterSpacing: "-0.01em", color: "var(--foreground)", margin: "0 0 20px" }}>
          Where Capital<br />
          <span style={{ color: "oklch(0.80 0.155 82)", fontStyle: "italic" }}>Meets Clarity.</span>
        </h1>
        <p style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "15px", lineHeight: 1.75, color: "var(--muted-foreground)", maxWidth: "360px", margin: 0 }}>
          Deep fundamental research for Indian equities — DCF valuations, screening, and the reasoning behind every number. Anything you want, everything you need.
        </p>
      </div>

      {/* Stats */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: "1px", background: "oklch(0.80 0.155 82 / 0.08)", borderRadius: "12px", overflow: "hidden", border: "1px solid oklch(0.80 0.155 82 / 0.08)", marginBottom: "52px" }}>
        {stats.map((s) => (
          <div key={s.label} style={{ background: "var(--card)", padding: "16px", textAlign: "center" }}>
            <div style={{ fontFamily: "'DM Mono', monospace", fontSize: "18px", fontWeight: 600, color: "oklch(0.80 0.155 82)", marginBottom: "4px" }}>{s.value}</div>
            <div style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "10px", fontWeight: 600, color: "var(--muted-foreground)", letterSpacing: "0.04em", textTransform: "uppercase", marginBottom: "2px" }}>{s.label}</div>
            <div style={{ fontFamily: "'DM Mono', monospace", fontSize: "9px", color: "var(--muted-foreground)" }}>{s.sub}</div>
          </div>
        ))}
      </div>

      {/* Rotating testimonials */}
      <TestimonialReel />

      {/* Audience */}
      <div style={{ marginTop: "48px", paddingTop: "28px", borderTop: "1px solid oklch(0.80 0.155 82 / 0.06)" }}>
        <div style={{ fontFamily: "'DM Mono', monospace", fontSize: "9px", color: "var(--muted-foreground)", letterSpacing: "0.25em", textTransform: "uppercase", marginBottom: "16px" }}>Built for India&rsquo;s self-directed investors</div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "20px", alignItems: "center" }}>
          {["Long-term investors", "Value investors", "DIY researchers", "Finance students", "Independent analysts"].map((b) => (
            <span key={b} style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "13px", fontWeight: 600, color: "var(--muted-foreground)", letterSpacing: "-0.01em" }}>{b}</span>
          ))}
        </div>
      </div>
    </div>
  );
}

/* ─────────────────────────────────────────────
   MAIN LOGIN PAGE
───────────────────────────────────────────── */
export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [authType, setAuthType] = useState<"email" | "phone">("email");
  const [step, setStep] = useState(1);
  const [otp, setOtp] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [loading, setLoading] = useState(false);
  const [remember, setRemember] = useState(false);
  const [focused, setFocused] = useState<string | null>(null);
  const [mounted, setMounted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resendCooldown, setResendCooldown] = useState(0);

  useEffect(() => { setTimeout(() => setMounted(true), 80); }, []);

  useEffect(() => {
    if (resendCooldown <= 0) return;
    const t = setTimeout(() => setResendCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [resendCooldown]);

  const handleResend = async () => {
    if (resendCooldown > 0) return;
    setError(null);
    setLoading(true);
    try {
      const res = await fetch("/api/auth/send-otp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phone }),
      });
      const data = await safeJson(res);
      if (!res.ok) throw new Error(friendlyMessage(res.status, data, "Couldn't resend the code. Please try again."));
      setOtp("");
      setResendCooldown(60);
    } catch (err: any) {
      setError(toUserMessage(err));
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      if (step === 1) {
        if (authType === "email") {
          const res = await fetch("/api/auth/login", {
            method: "POST",
            credentials: "include",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email, password }),
          });
          const data = await safeJson(res);
          if (!res.ok) throw new Error(friendlyMessage(res.status, data, "Invalid email or password."));
          // Session is now held in the httpOnly cookie set by the backend.
          localStorage.setItem("user", JSON.stringify(data.user || {}));
          router.push(safeNext());
        } else {
          const res = await fetch("/api/auth/send-otp", {
            method: "POST",
            credentials: "include",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ phone }),
          });
          const data = await safeJson(res);
          if (!res.ok) throw new Error(friendlyMessage(res.status, data, "Couldn't send the code. Please try again."));
          setResendCooldown(60);
          setStep(2);
        }
      } else if (step === 2) {
        const res = await fetch("/api/auth/verify-otp", {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ phone, token: otp }),
        });
        const data = await safeJson(res);
        if (!res.ok) throw new Error(friendlyMessage(res.status, data, "That code didn't work. Please re-check it and try again."));
        localStorage.setItem("user", JSON.stringify(data.user || {}));
        router.push(safeNext());
      }
    } catch (err: any) {
      setError(toUserMessage(err));
    } finally {
      setLoading(false);
    }
  };

  const handleBiometricLogin = async () => {
    setError(null);
    setLoading(true);
    try {
      const resp = await fetch("/api/auth/webauthn/login/options", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (!resp.ok) {
        const d = await safeJson(resp);
        throw new Error(friendlyMessage(resp.status, d, "Couldn't start biometric login. Are you registered on this device?"));
      }
      
      const data = await safeJson(resp);
      const sessionId = data.session_id;
      delete data.session_id;

      let asseResp;
      try {
        asseResp = await startAuthentication({ optionsJSON: data });
      } catch (error: any) {
        throw new Error(error.name === "NotAllowedError" ? "Biometric login cancelled." : "Authentication failed.");
      }

      const verifyResp = await fetch("/api/auth/webauthn/login/verify", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId, credential: asseResp }),
      });

      const verifyData = await safeJson(verifyResp);
      if (!verifyResp.ok) throw new Error(friendlyMessage(verifyResp.status, verifyData, "Biometric sign-in failed. Please try again."));
      localStorage.setItem("user", JSON.stringify(verifyData.user || {}));
      router.push(safeNext());
    } catch (err: any) {
      setError(toUserMessage(err));
    } finally {
      setLoading(false);
    }
  };

  const handleGoogleLogin = async () => {
    const redirectUri = window.location.origin + "/login";
    // Fetch the client_id at runtime so each host (intrynsic.ai vs
    // dev.intrynsic.ai) uses its own Google OAuth client — a single Next build
    // serves both, so it can't be baked in via NEXT_PUBLIC_*.
    try {
      const res = await fetch("/api/google/client_id");
      const { client_id } = await res.json();
      if (!client_id) return alert("Google Client ID not configured");
      window.location.href = `https://accounts.google.com/o/oauth2/v2/auth?client_id=${client_id}&redirect_uri=${encodeURIComponent(redirectUri)}&response_type=code&scope=email%20profile&state=google`;
    } catch {
      alert("Could not start Google sign-in. Please try again.");
    }
  };

  const handleGithubLogin = () => {
    const clientId = process.env.NEXT_PUBLIC_GITHUB_CLIENT_ID;
    if (!clientId) {
      alert("GitHub Client ID not configured in .env.local");
      return;
    }
    const redirectUri = window.location.origin + "/login";
    window.location.href = `https://github.com/login/oauth/authorize?client_id=${clientId}&redirect_uri=${encodeURIComponent(redirectUri)}&scope=user:email&state=github`;
  };

  // Handle OAuth Callback
  useEffect(() => {
    if (mounted) {
      const urlParams = new URLSearchParams(window.location.search);
      const code = urlParams.get("code");
      const state = urlParams.get("state");
      
      if (code && state) {
        setLoading(true);
        // Clean URL
        window.history.replaceState({}, document.title, window.location.pathname);
        
        const endpoint = state === "google" ? "/api/auth/google-login" : "/api/auth/github-login";
        // Send the exact redirect_uri used for consent so Google's token
        // exchange matches per-host (intrynsic.ai vs dev.intrynsic.ai).
        const redirectUri = window.location.origin + "/login";

        fetch(endpoint, {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code, redirect_uri: redirectUri })
        })
        .then(async res => ({ ok: res.ok, status: res.status, data: await safeJson(res) }))
        .then(({ ok, status, data }) => {
          if (!ok) throw new Error(friendlyMessage(status, data, "Sign-in failed. Please try again."));
          localStorage.setItem("user", JSON.stringify(data.user || {}));
          router.push(safeNext());
        })
        .catch(err => {
          setError(toUserMessage(err));
          setLoading(false);
        });
      }
    }
  }, [mounted]);



  const inputStyle = (name: string) => ({
    width: "100%",
    background: focused === name ? "oklch(0.80 0.155 82 / 0.08)" : "var(--input)",
    border: `1px solid ${focused === name ? "oklch(0.80 0.155 82 / 0.5)" : "var(--border)"}`,
    borderRadius: "8px",
    padding: "13px 16px 13px 42px",
    fontFamily: "'DM Mono', monospace",
    fontSize: "13px",
    color: "var(--foreground)",
    outline: "none",
    transition: "all 0.2s",
    caretColor: "oklch(0.80 0.155 82)",
    boxShadow: focused === name ? "0 0 0 3px oklch(0.80 0.155 82 / 0.06), 0 0 15px oklch(0.80 0.155 82 / 0.06)" : "none",
  } as React.CSSProperties);

  return (
    <>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@0,700;1,400;1,700&family=DM+Sans:wght@400;500;600&family=DM+Mono:wght@400;500;600&display=swap');
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body { background: var(--background); color: var(--foreground); }
        ::placeholder { color: var(--muted-foreground) !important; opacity: 0.7 !important; }
        @keyframes ticker { from { transform: translateX(0); } to { transform: translateX(-33.333%); } }
        @keyframes pulse { 0%,100% { opacity:0.7; } 50% { opacity:1; } }
        @keyframes fadeUp { from { opacity:0; transform:translateY(20px); } to { opacity:1; transform:translateY(0); } }
        @keyframes fadeRight { from { opacity:0; transform:translateX(-20px); } to { opacity:1; transform:translateX(0); } }
        @keyframes spin { to { transform: rotate(360deg); } }
        @keyframes shimmer { from { background-position: -200% 0; } to { background-position: 200% 0; } }
        .form-enter { animation: fadeUp 0.65s cubic-bezier(0.16,1,0.3,1) both 0.1s; }
        .panel-enter { animation: fadeRight 0.65s cubic-bezier(0.16,1,0.3,1) both; }
        .divider { height:1px; background: linear-gradient(90deg, transparent, oklch(0.80 0.155 82 / 0.12), transparent); }
        .social-btn { background: var(--overlay-subtle); border: 1px solid var(--glass-border); color: var(--foreground); border-radius: 8px; padding: 12px; cursor: pointer; display:flex; align-items:center; justify-content:center; gap:8px; font-family:'DM Sans',sans-serif; font-size:13px; font-weight:500; transition:all 0.2s; width:100%; }
        .social-btn:hover { background: oklch(0.80 0.155 82 / 0.05); border-color: oklch(0.80 0.155 82 / 0.2); color: oklch(0.86 0.14 86); }
        .submit-btn { width:100%; background: linear-gradient(135deg, oklch(0.80 0.155 82) 0%, oklch(0.86 0.14 86) 100%); border:none; color:var(--primary-foreground); border-radius:8px; padding:14px 24px; font-family:'DM Sans',sans-serif; font-weight:700; font-size:13px; letter-spacing:0.08em; text-transform:uppercase; cursor:pointer; transition:all 0.25s; position:relative; overflow:hidden; }
        .submit-btn:hover:not(:disabled) { transform:translateY(-1px); box-shadow:0 8px 32px oklch(0.80 0.155 82 / 0.25); }
        .submit-btn:active:not(:disabled) { transform:translateY(0); }
        .submit-btn:disabled { opacity:0.5; cursor:not-allowed; }
        .submit-btn::after { content:''; position:absolute; inset:0; background:linear-gradient(90deg, transparent 0%, var(--glass-border) 50%, transparent 100%); background-size:200% 100%; opacity:0; transition:opacity 0.3s; }
        .submit-btn:hover::after { opacity:1; animation: shimmer 1.2s infinite; }
        input:-webkit-autofill { -webkit-box-shadow: 0 0 0 100px var(--card) inset !important; -webkit-text-fill-color: var(--foreground) !important; }
      `}</style>

      <div style={{ minHeight: "100vh", background: "var(--background)", display: "flex", flexDirection: "column", position: "relative", overflow: "hidden" }}>
        <div style={{ position: "fixed", top: 20, right: 20, zIndex: 50 }}><ThemeToggle variant="icon" /></div>
        {/* Back Button */}
        <Link href="/" className="back-btn" style={{ position: "absolute", top: "24px", left: "24px", zIndex: 50, display: "flex", alignItems: "center", gap: "8px", color: "var(--muted-foreground)", textDecoration: "none", fontFamily: "'DM Sans', sans-serif", fontSize: "14px", fontWeight: 500, transition: "color 0.2s" }}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m12 19-7-7 7-7"/><path d="M19 12H5"/></svg>
          <span>Back to Home</span>
        </Link>
        <style>{`.back-btn:hover { color: var(--foreground) !important; }`}</style>
        {/* Background canvas */}
        <div style={{ position: "absolute", inset: 0, zIndex: 0 }}>
          <MarketCanvas />
        </div>

        {/* Top vignette */}
        <div style={{ position: "absolute", top: 0, left: 0, right: 0, height: "160px", background: "linear-gradient(to bottom, var(--background), transparent)", zIndex: 1, pointerEvents: "none" }} />

        {/* Ticker */}
        <div style={{ position: "relative", zIndex: 10 }}>
          <Ticker />
        </div>

        {/* Horizontal rule with logo center */}
        <div style={{ position: "absolute", top: 0, left: 0, right: 0, height: "1px", background: "oklch(0.80 0.155 82 / 0.06)", zIndex: 5 }} />

        {/* Main layout */}
        <div style={{ flex: 1, display: "flex", justifyContent: "center", position: "relative", zIndex: 10, maxWidth: "1100px", margin: "0 auto", width: "100%" }}>
          {/* Left panel — hidden on mobile */}
          <div className="panel-enter" style={{ flex: 1, maxWidth: "550px", position: "relative", borderRight: "1px solid oklch(0.80 0.155 82 / 0.06)" }} id="showcase">
            <style>{`@media(max-width:900px){#showcase{display:none;}}`}</style>
            <ShowcasePanel />
          </div>

          {/* Right panel — form */}
          <div style={{ width: "100%", maxWidth: "480px", flexShrink: 0, display: "flex", alignItems: "center", justifyContent: "center", padding: "48px 32px" }}>
            <div className="form-enter" style={{ width: "100%", maxWidth: "420px", background: "var(--glass-bg)", backdropFilter: "blur(20px)", padding: "40px", borderRadius: "24px", border: "1px solid var(--glass-border)", boxShadow: "0 25px 50px -12px rgba(0,0,0,0.5), inset 0 1px 0 var(--glass-border)" }}>
              {/* Mobile logo */}
              <div style={{ display: "none", marginBottom: "32px" }} id="mobile-logo">
                <style>{`@media(max-width:900px){#mobile-logo{display:flex;align-items:center;gap:12px;}}`}</style>
                <div style={{ width: "36px", height: "36px", borderRadius: "8px", background: "linear-gradient(135deg, oklch(0.80 0.155 82), oklch(0.70 0.15 82))", display: "flex", alignItems: "center", justifyContent: "center" }}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none"><path d="M7 5h10M7 19h10M12 5v14" stroke="var(--primary-foreground)" strokeWidth="2.5" strokeLinecap="round"/></svg>
                </div>
                <span style={{ fontFamily: "'Playfair Display', serif", fontWeight: 700, fontSize: "18px", color: "var(--foreground)" }}>Intrynsic</span>
              </div>

              {/* Error banner */}
              {error && (
                <div style={{ marginBottom: "16px", padding: "11px 14px", borderRadius: "8px", border: "1px solid rgba(185,78,78,0.35)", background: "rgba(185,78,78,0.08)", display: "flex", alignItems: "flex-start", gap: "10px" }}>
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#b86b6b" strokeWidth="2" style={{ flexShrink: 0, marginTop: "1px" }}><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
                  <span style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "12px", color: "#b86b6b", lineHeight: 1.5 }}>{error}</span>
                  <button type="button" onClick={() => setError(null)} style={{ marginLeft: "auto", background: "none", border: "none", cursor: "pointer", color: "#b86b6b", padding: "0" }}>✕</button>
                </div>
              )}

              {/* Form header */}
              <div style={{ marginBottom: "36px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "14px" }}>
                  <div style={{ width: "4px", height: "4px", borderRadius: "50%", background: "oklch(0.80 0.155 82)" }} />
                  <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "9px", color: "var(--muted-foreground)", letterSpacing: "0.3em", textTransform: "uppercase" }}>Secure Access</span>
                </div>
                <h2 style={{ fontFamily: "'Playfair Display', serif", fontSize: "32px", fontWeight: 700, color: "var(--foreground)", lineHeight: 1.15, marginBottom: "10px" }}>
                  {step === 1 ? "Welcome back." : "Verify your number."}
                </h2>
                <p style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "14px", color: "var(--muted-foreground)" }}>
                  {step === 1 ? "Sign in to access your intelligence dashboard." : "Enter the 6-digit code sent to your phone."}
                </p>
              </div>

              {step === 1 && (
                <>
                  {/* Top Level Passkey / Biometrics */}
                  <button type="button" className="social-btn" onClick={handleBiometricLogin} disabled={loading} style={{ marginBottom: "24px", background: "var(--card)", border: "1px solid oklch(0.80 0.155 82 / 0.5)", color: "oklch(0.80 0.155 82)", fontWeight: 700, padding: "16px", boxShadow: "0 4px 14px oklch(0.80 0.155 82 / 0.15)" }}>
                    {loading ? (
                      <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "10px" }}>
                        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ animation: "spin 1s linear infinite" }}><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>
                        Authenticating...
                      </span>
                    ) : (
                      <>
                        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>
                        Sign in with Passkey
                      </>
                    )}
                  </button>

                  <div style={{ display: "flex", alignItems: "center", gap: "12px", margin: "0 0 24px 0" }}>
                    <div className="divider" style={{ flex: 1 }} />
                    <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.1em" }}>or use email/phone</span>
                    <div className="divider" style={{ flex: 1 }} />
                  </div>
                </>
              )}

              {step === 1 ? (
                <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
                  {/* Auth Type Toggle */}
                  <div style={{ display: "flex", background: "var(--overlay-subtle)", borderRadius: "8px", padding: "4px", border: "1px solid var(--glass-border)", marginBottom: "8px" }}>
                    <button type="button" onClick={() => setAuthType("email")}
                      style={{ flex: 1, padding: "8px", borderRadius: "6px", border: "none", background: authType === "email" ? "oklch(0.80 0.155 82 / 0.1)" : "transparent", color: authType === "email" ? "oklch(0.80 0.155 82)" : "var(--muted-foreground)", fontFamily: "'DM Sans', sans-serif", fontSize: "12px", fontWeight: 600, cursor: "pointer", transition: "all 0.2s" }}>
                      Email
                    </button>
                    <button type="button" onClick={() => setAuthType("phone")}
                      style={{ flex: 1, padding: "8px", borderRadius: "6px", border: "none", background: authType === "phone" ? "oklch(0.80 0.155 82 / 0.1)" : "transparent", color: authType === "phone" ? "oklch(0.80 0.155 82)" : "var(--muted-foreground)", fontFamily: "'DM Sans', sans-serif", fontSize: "12px", fontWeight: 600, cursor: "pointer", transition: "all 0.2s" }}>
                      Phone
                    </button>
                  </div>

                  {/* Email or Phone */}
                  {authType === "email" ? (
                    <div>
                      <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>Email</label>
                      <div style={{ position: "relative" }}>
                        <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.55 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.80 0.155 82)" strokeWidth="1.5">
                          <path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/>
                        </svg>
                        <input
                          type="email" placeholder="name@fund.com" value={email}
                          onChange={(e) => setEmail(e.target.value)}
                          onFocus={() => setFocused("email")}
                          onBlur={() => setFocused(null)}
                          style={inputStyle("email")} required
                        />
                      </div>
                    </div>
                  ) : (
                    <div>
                      <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>Phone Number</label>
                      <div style={{ position: "relative" }}>
                        <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.55 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.80 0.155 82)" strokeWidth="1.5">
                          <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/>
                        </svg>
                        <input type="tel" placeholder="+919876543210" value={phone}
                          onChange={(e) => setPhone(normalizeIndianPhone(e.target.value))}
                          onFocus={() => setFocused("phone")} onBlur={() => setFocused(null)}
                          style={inputStyle("phone")} required />
                      </div>
                    </div>
                  )}

                {/* Password (only if email) */}
                {authType === "email" && (
                  <div>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
                      <label style={{ fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.2em", textTransform: "uppercase" }}>Password</label>
                      <Link href="/forgot-password" style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "11px", color: "var(--muted-foreground)", textDecoration: "none", transition: "color 0.2s" }}
                        onMouseEnter={(e) => (e.currentTarget.style.color = "oklch(0.80 0.155 82)")}
                        onMouseLeave={(e) => (e.currentTarget.style.color = "var(--muted-foreground)")}>
                        Forgot password
                      </Link>
                    </div>
                    <div style={{ position: "relative" }}>
                      <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.55 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.80 0.155 82)" strokeWidth="1.5">
                        <rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>
                      </svg>
                      <input
                        type={showPw ? "text" : "password"} placeholder="••••••••••••" value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        onFocus={() => setFocused("password")}
                        onBlur={() => setFocused(null)}
                        style={{ ...inputStyle("password"), paddingRight: "42px" }} required={authType === "email"}
                      />
                      <button type="button" onClick={() => setShowPw(!showPw)}
                        style={{ position: "absolute", right: "14px", top: "50%", transform: "translateY(-50%)", background: "none", border: "none", cursor: "pointer", color: "var(--muted-foreground)", transition: "color 0.2s", padding: "4px" }}
                        onMouseEnter={(e) => (e.currentTarget.style.color = "oklch(0.80 0.155 82)")}
                        onMouseLeave={(e) => (e.currentTarget.style.color = "var(--muted-foreground)")}>
                        {showPw
                          ? <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><line x1="1" y1="1" x2="23" y2="23"/></svg>
                          : <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
                        }
                      </button>
                    </div>
                  </div>
                )}

                {/* Remember */}
                <label style={{ display: "flex", alignItems: "center", gap: "10px", cursor: "pointer", userSelect: "none" }}>
                  <div onClick={() => setRemember(!remember)}
                    style={{ width: "16px", height: "16px", borderRadius: "4px", border: `1px solid ${remember ? "oklch(0.80 0.155 82 / 0.5)" : "var(--glass-border)"}`, background: remember ? "oklch(0.80 0.155 82 / 0.15)" : "transparent", display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0, transition: "all 0.2s", cursor: "pointer" }}>
                    {remember && <svg width="9" height="9" viewBox="0 0 12 12" fill="none" stroke="oklch(0.80 0.155 82)" strokeWidth="2.5"><polyline points="2,6 5,9 10,3"/></svg>}
                  </div>
                  <span style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "12px", color: "var(--muted-foreground)" }}>Keep me signed in for 30 days</span>
                </label>

                <div style={{ marginTop: "6px" }}>
                  <button type="submit" className="submit-btn" disabled={loading}>
                    {loading
                      ? <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "10px" }}>
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ animation: "spin 1s linear infinite" }}><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>
                          Authenticating…
                        </span>
                      : <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "10px" }}>
                          {authType === "phone" ? "Send OTP" : "Access Dashboard"}
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
                        </span>
                    }
                  </button>
                </div>
              </form>
              ) : (
              /* OTP Form */
              <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "14px" }} className="step-content">
                <div>
                  <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>6-Digit OTP</label>
                  <div style={{ position: "relative" }}>
                    <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.55 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.80 0.155 82)" strokeWidth="1.5">
                      <rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>
                    </svg>
                    <input type="text" placeholder="123456" value={otp} maxLength={6}
                      onChange={(e) => setOtp(e.target.value.replace(/\D/g, ""))}
                      onFocus={() => setFocused("otp")} onBlur={() => setFocused(null)}
                      style={inputStyle("otp")} required />
                  </div>
                </div>

                <div style={{ marginTop: "6px" }}>
                  <button type="submit" className="submit-btn" disabled={loading || otp.length < 6}>
                    {loading
                      ? <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "10px" }}>
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ animation: "spin 1s linear infinite" }}><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>
                          Verifying…
                        </span>
                      : <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "10px" }}>
                          Verify & Access Dashboard
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
                        </span>
                    }
                  </button>
                </div>
                <div style={{ textAlign: "center", marginTop: "14px" }}>
                  <span style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "12px", color: "#71717a" }}>
                    Didn't receive it?{" "}
                  </span>
                  <button
                    type="button"
                    onClick={handleResend}
                    disabled={resendCooldown > 0 || loading}
                    style={{ background: "none", border: "none", cursor: resendCooldown > 0 ? "not-allowed" : "pointer", fontFamily: "'DM Sans', sans-serif", fontSize: "12px", fontWeight: 600, color: resendCooldown > 0 ? "#52525b" : "oklch(0.80 0.155 82)", padding: 0 }}
                  >
                    {resendCooldown > 0 ? `Resend in ${resendCooldown}s` : "Resend code"}
                  </button>
                </div>
                <div style={{ textAlign: "center", marginTop: "8px" }}>
                  <button type="button" onClick={() => { setStep(1); setError(null); setOtp(""); }} style={{ background: "none", border: "none", color: "#52525b", fontSize: "12px", cursor: "pointer", fontFamily: "'DM Sans', sans-serif" }}>
                    ← Change phone number
                  </button>
                </div>
              </form>
              )}

              {/* Divider */}
              <div style={{ display: "flex", alignItems: "center", gap: "12px", margin: "24px 0" }}>
                <div className="divider" style={{ flex: 1 }} />
                <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.1em" }}>or continue with</span>
                <div className="divider" style={{ flex: 1 }} />
              </div>



              {/* Social */}
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px" }}>
                <button type="button" className="social-btn" onClick={handleGoogleLogin}>
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none"><path d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" fill="#4285F4"/><path d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" fill="#34A853"/><path d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z" fill="#FBBC05"/><path d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z" fill="#EA4335"/></svg>
                  Google
                </button>
                <button type="button" className="social-btn" onClick={handleGithubLogin}>
                  <svg width="15" height="15" fill="currentColor" viewBox="0 0 24 24"><path d="M12 0c-6.626 0-12 5.373-12 12 0 5.302 3.438 9.8 8.207 11.387.599.111.793-.261.793-.577v-2.234c-3.338.726-4.033-1.416-4.033-1.416-.546-1.387-1.333-1.756-1.333-1.756-1.089-.745.083-.729.083-.729 1.205.084 1.839 1.237 1.839 1.237 1.07 1.834 2.807 1.304 3.492.997.107-.775.418-1.305.762-1.604-2.665-.305-5.467-1.334-5.467-5.931 0-1.311.469-2.381 1.236-3.221-.124-.303-.535-1.524.117-3.176 0 0 1.008-.322 3.301 1.23.957-.266 1.983-.399 3.003-.404 1.02.005 2.047.138 3.006.404 2.291-1.552 3.297-1.23 3.297-1.23.653 1.653.242 2.874.118 3.176.77.84 1.235 1.911 1.235 3.221 0 4.609-2.807 5.624-5.479 5.921.43.372.823 1.102.823 2.222v3.293c0 .319.192.694.801.576 4.765-1.589 8.199-6.086 8.199-11.386 0-6.627-5.373-12-12-12z"/></svg>
                  GitHub
                </button>
              </div>

              {/* Footer */}
              <p style={{ textAlign: "center", fontFamily: "'DM Sans', sans-serif", fontSize: "12px", color: "var(--muted-foreground)", marginTop: "28px" }}>
                New to Intrynsic?{" "}
                <Link href="/signup" style={{ color: "oklch(0.80 0.155 82)", textDecoration: "none", fontWeight: 600 }}
                  onMouseEnter={(e) => (e.currentTarget.style.opacity = "0.75")}
                  onMouseLeave={(e) => (e.currentTarget.style.opacity = "1")}>
                  Create your account →
                </Link>
              </p>

              {/* Security note */}
              <div style={{ marginTop: "24px", display: "flex", alignItems: "center", justifyContent: "center", gap: "8px" }}>
                <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="var(--muted-foreground)" strokeWidth="1.5"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
                <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.1em" }}>Privacy-first · Your data stays yours</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}