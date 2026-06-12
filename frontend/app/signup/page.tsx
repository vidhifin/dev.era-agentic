"use client";

import { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import Script from "next/script";
import { ThemeToggle } from "@/components/theme-toggle";

// Normalize an Indian mobile number to +91XXXXXXXXXX (see login page for rules).
function normalizeIndianPhone(raw: string): string {
  const hadPlus = raw.trimStart().startsWith("+");
  let d = raw.replace(/\D/g, "");
  if (hadPlus) return "+" + d;
  d = d.replace(/^0+/, "");
  if (d.startsWith("91") && d.length === 12) return "+" + d;
  if (d.length > 10) return "+91" + d.slice(-10);
  if (d.length === 10) return "+91" + d;
  return d;
}

/* ─────────────────────────────────────────────
   Types
───────────────────────────────────────────── */
interface FormData {
  name: string;
  email: string;
  phone: string;
  password: string;
  agree: boolean;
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

      ctx.strokeStyle = isDark ? "rgba(180,160,100,0.035)" : "rgba(9,16,14,0.04)";
      ctx.lineWidth = 1;
      for (let y = 0; y < h; y += 40) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
      }
      for (let x = 0; x < w; x += 60) {
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
      }

      const drawLine = (pts: number[], colorStart: string, colorEnd: string, fillColor: string, offset: number) => {
        const min = Math.min(...pts), max = Math.max(...pts);
        const range = max - min || 1;
        const padT = h * 0.1, padB = h * 0.15;
        const toY = (v: number) => padT + ((max - v) / range) * (h - padT - padB);
        const step = w / (pts.length - 1);
        const shift = (frame * 0.4 + offset) % (step * pts.length);

        ctx.save();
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
  { s: "NIFTY 50", v: "21,894.55", c: "+0.76%", up: true },
  { s: "SENSEX", v: "72,500.12", c: "+0.94%", up: true },
  { s: "RELIANCE", v: "2,847.30", c: "+1.24%", up: true },
  { s: "TCS", v: "3,921.15", c: "+0.87%", up: true },
  { s: "HDFC BANK", v: "1,654.80", c: "−0.42%", up: false },
  { s: "BAJFINANCE", v: "6,832.40", c: "+0.63%", up: true },
  { s: "INFY", v: "1,423.65", c: "+2.11%", up: true },
  { s: "WIPRO", v: "452.90", c: "−0.18%", up: false },
];

function Ticker() {
  return (
    <div style={{ overflow: "hidden", borderBottom: "1px solid oklch(0.80 0.155 82 / 0.08)", background: "var(--background)" }}>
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
   PLAN DEFINITIONS
───────────────────────────────────────────── */
const PLANS = [
  {
    id: "Starter",
    price: "₹0",
    period: "/ month",
    tag: null,
    desc: "For the curious investor",
    features: ["5 AI queries per day", "Basic chart overlays", "100 instruments", "Community access"],
    accent: "var(--muted-foreground)",
    accentFg: "oklch(0.80 0.155 82 / 0.15)",
  },
  {
    id: "Professional",
    price: "₹999",
    period: "/ month",
    tag: "Most Popular",
    desc: "For the serious investor",
    features: ["Unlimited AI queries", "Real-time alerts + screener", "All 5,200+ instruments", "Priority support", "Portfolio attribution", "Backtesting engine"],
    accent: "oklch(0.80 0.155 82)",
    accentFg: "oklch(0.80 0.155 82 / 0.08)",
  },
];

/* ─────────────────────────────────────────────
   PASSWORD STRENGTH
───────────────────────────────────────────── */
function pwStrength(pw: string): number {
  let s = 0;
  if (pw.length >= 8) s++;
  if (/[A-Z]/.test(pw)) s++;
  if (/[0-9]/.test(pw)) s++;
  if (/[^A-Za-z0-9]/.test(pw)) s++;
  return s;
}

const STRENGTH_LABELS = ["", "Weak", "Fair", "Good", "Strong"];
const STRENGTH_COLORS = ["", "#b86b6b", "#c8a040", "#a8b870", "#6ea87e"];

/* ─────────────────────────────────────────────
   MAIN SIGNUP PAGE
───────────────────────────────────────────── */
export default function SignupPage() {
  const router = useRouter();
  const [step, setStep] = useState(1);
  const [plan, setPlan] = useState("Professional");
  const [showPw, setShowPw] = useState(false);
  const [loading, setLoading] = useState(false);
  const [form, setForm] = useState<FormData>({ name: "", email: "", phone: "", password: "", agree: false });
  const [authType, setAuthType] = useState<"email" | "phone">("email");
  const [focused, setFocused] = useState<string | null>(null);
  const [otp, setOtp] = useState("");
  const [mounted, setMounted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resendCooldown, setResendCooldown] = useState(0);

  useEffect(() => { setTimeout(() => setMounted(true), 80); }, []);

  // Countdown timer for resend
  useEffect(() => {
    if (resendCooldown <= 0) return;
    const t = setTimeout(() => setResendCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [resendCooldown]);

  const strength = pwStrength(form.password);

  // Parse JSON defensively — a non-JSON body (proxy 502, plain-text 500, empty)
  // must never surface a raw "JSON.parse" error to the user.
  const safeJson = async (res: Response): Promise<any> => {
    try { return await res.json(); } catch { return {}; }
  };
  // Build a user-facing message; never expose server internals on 5xx.
  const friendly = (status: number, data: any, fallback: string): string =>
    data?.detail || data?.message ||
    (status >= 500 ? "Something went wrong on our end. Please try again in a moment." : fallback);

  // Normalise ANY caught error into a friendly message — never show raw
  // technical errors (network failures, JSON.parse, undefined, etc.).
  const toUserMessage = (err: any): string => {
    const m = typeof err?.message === "string" ? err.message : "";
    if (/failed to fetch|networkerror|load failed|fetch/i.test(m))
      return "Couldn't reach the server. Please check your connection and try again.";
    if (!m || /json|parse|unexpected|undefined|null|cannot read|is not/i.test(m))
      return "Something went wrong. Please try again.";
    return m;
  };

  const sendPhoneOtp = async () => {
    const res = await fetch("/api/auth/send-otp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ phone: form.phone }),
    });
    const data = await safeJson(res);
    if (!res.ok) throw new Error(friendly(res.status, data, "Couldn't send the code. Please try again."));
  };

  const handleResend = async () => {
    if (resendCooldown > 0) return;
    setError(null);
    setLoading(true);
    try {
      if (authType === "phone") await sendPhoneOtp();
      else {
        const res = await fetch("/api/auth/send-email-otp", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: form.name, email: form.email, password: form.password }),
        });
        const data = await safeJson(res);
        if (!res.ok) throw new Error(friendly(res.status, data, "Couldn't resend the code. Please try again."));
      }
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
    if (step === 1) { setStep(2); return; }

    setLoading(true);
    try {
      if (step === 2) {
        if (authType === "email") {
          const res = await fetch("/api/auth/send-email-otp", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: form.name, email: form.email, password: form.password }),
          });
          const data = await safeJson(res);
          if (!res.ok) throw new Error(friendly(res.status, data, "Couldn't send the verification code. Please try again."));
        } else {
          await sendPhoneOtp();
        }
        setResendCooldown(60);
        setStep(3);
      } else if (step === 3) {
        if (authType === "email") {
          const res = await fetch("/api/auth/verify-email-otp", {
            method: "POST",
            credentials: "include",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: form.name, email: form.email, password: form.password, token: otp }),
          });
          const data = await safeJson(res);
          if (!res.ok) throw new Error(friendly(res.status, data, "That code didn't work. Please re-check it and try again."));
          localStorage.setItem("user", JSON.stringify(data.user || {}));
          router.push("/dashboard");
        } else {
          const res = await fetch("/api/auth/verify-otp", {
            method: "POST",
            credentials: "include",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ phone: form.phone, token: otp }),
          });
          const data = await safeJson(res);
          if (!res.ok) throw new Error(friendly(res.status, data, "That code didn't work. Please re-check it and try again."));
          localStorage.setItem("user", JSON.stringify(data.user || {}));
          router.push("/dashboard");
        }
      }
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
    if (!clientId) return alert("GitHub Client ID not configured in .env.local");
    const redirectUri = window.location.origin + "/login";
    window.location.href = `https://github.com/login/oauth/authorize?client_id=${clientId}&redirect_uri=${encodeURIComponent(redirectUri)}&scope=user:email&state=github`;
  };

  // Handle OAuth Callback (if they arrive back on the signup page instead of login)
  useEffect(() => {
    if (mounted) {
      const urlParams = new URLSearchParams(window.location.search);
      const code = urlParams.get("code");
      const state = urlParams.get("state");
      
      if (code && state) {
        setLoading(true);
        window.history.replaceState({}, document.title, window.location.pathname);
        const endpoint = state === "google" ? "/api/auth/google-login" : "/api/auth/github-login";
        // Send the exact redirect_uri used for consent (always /login) so
        // Google's token exchange matches per-host.
        const redirectUri = window.location.origin + "/login";
        fetch(endpoint, {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code, redirect_uri: redirectUri })
        })
        .then(res => res.json().then(data => ({ ok: res.ok, data })))
        .then(({ ok, data }) => {
          if (!ok) throw new Error(data.detail || data.message || "Login failed");
          localStorage.setItem("user", JSON.stringify(data.user));
          router.push("/dashboard");
        })
        .catch(err => {
          setError(err.message);
          setLoading(false);
        });
      }
    }
  }, [mounted]);



  const inputStyle = (name: string): React.CSSProperties => ({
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
  });

  return (
    <>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@0,700;1,400;1,700&family=DM+Sans:wght@400;500;600&family=DM+Mono:wght@400;500;600&display=swap');
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body { background: var(--background); color: var(--foreground); }
        ::placeholder { color: var(--muted-foreground) !important; opacity: 0.7 !important; }
        @keyframes ticker { from { transform: translateX(0); } to { transform: translateX(-33.333%); } }
        @keyframes fadeUp { from { opacity:0; transform:translateY(20px); } to { opacity:1; transform:translateY(0); } }
        @keyframes fadeLeft { from { opacity:0; transform:translateX(20px); } to { opacity:1; transform:translateX(0); } }
        @keyframes spin { to { transform:rotate(360deg); } }
        @keyframes stepIn { from { opacity:0; transform:translateX(14px); } to { opacity:1; transform:translateX(0); } }
        @keyframes shimmer { from { background-position:-200% 0; } to { background-position:200% 0; } }
        @keyframes checkPop { 0% { transform:scale(0); opacity:0; } 60% { transform:scale(1.3); } 100% { transform:scale(1); opacity:1; } }
        .form-enter { animation: fadeUp 0.65s cubic-bezier(0.16,1,0.3,1) both 0.1s; }
        .panel-enter { animation: fadeLeft 0.65s cubic-bezier(0.16,1,0.3,1) both; }
        .step-content { animation: stepIn 0.35s cubic-bezier(0.16,1,0.3,1) both; }
        .divider { height:1px; background:linear-gradient(90deg, transparent, oklch(0.80 0.155 82 / 0.1), transparent); }
        .social-btn { background:var(--overlay-subtle); border:1px solid var(--glass-border); color:var(--foreground); border-radius:8px; padding:12px; cursor:pointer; display:flex; align-items:center; justify-content:center; gap:8px; font-family:'DM Sans',sans-serif; font-size:13px; font-weight:500; transition:all 0.2s; width:100%; }
        .social-btn:hover { background:oklch(0.80 0.155 82 / 0.05); border-color:oklch(0.80 0.155 82 / 0.2); color:oklch(0.86 0.14 86); }
        .submit-btn { width:100%; background:linear-gradient(135deg,oklch(0.80 0.155 82) 0%,oklch(0.86 0.14 86) 100%); border:none; color:var(--primary-foreground); border-radius:8px; padding:14px 24px; font-family:'DM Sans',sans-serif; font-weight:700; font-size:13px; letter-spacing:0.08em; text-transform:uppercase; cursor:pointer; transition:all 0.25s; position:relative; overflow:hidden; }
        .submit-btn:hover:not(:disabled) { transform:translateY(-1px); box-shadow:0 8px 32px oklch(0.80 0.155 82 / 0.25); }
        .submit-btn:active:not(:disabled) { transform:translateY(0); }
        .submit-btn:disabled { opacity:0.45; cursor:not-allowed; }
        .submit-btn::after { content:''; position:absolute; inset:0; background:linear-gradient(90deg,transparent 0%,var(--glass-border) 50%,transparent 100%); background-size:200% 100%; opacity:0; transition:opacity 0.3s; }
        .submit-btn:hover::after { opacity:1; animation:shimmer 1.2s infinite; }
        .ghost-btn { background:var(--overlay-subtle); border:1px solid var(--glass-border); color:var(--muted-foreground); border-radius:8px; padding:14px 20px; font-family:'DM Sans',sans-serif; font-weight:600; font-size:12px; letter-spacing:0.08em; text-transform:uppercase; cursor:pointer; transition:all 0.2s; }
        .ghost-btn:hover { border-color:oklch(0.80 0.155 82 / 0.2); color:var(--foreground); }
        .plan-card { border:1px solid var(--overlay-hover); border-radius:12px; padding:20px; cursor:pointer; transition:all 0.25s; background:var(--overlay-subtle); position:relative; }
        .plan-card:hover { border-color:oklch(0.80 0.155 82 / 0.2); }
        .plan-card.active-plan { border-color:oklch(0.80 0.155 82 / 0.4); background:oklch(0.80 0.155 82 / 0.04); box-shadow:0 0 0 1px oklch(0.80 0.155 82 / 0.15), inset 0 1px 0 oklch(0.80 0.155 82 / 0.08); }
        input:-webkit-autofill { -webkit-box-shadow:0 0 0 100px var(--card) inset !important; -webkit-text-fill-color:var(--foreground) !important; }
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

        {/* Main layout */}
        <div style={{ flex: 1, display: "flex", justifyContent: "center", position: "relative", zIndex: 10, maxWidth: "1100px", margin: "0 auto", width: "100%" }}>

          {/* Left — form column */}
          <div style={{ width: "100%", maxWidth: "520px", flexShrink: 0, display: "flex", alignItems: "center", justifyContent: "center", padding: "48px 32px" }}>
            <div className="form-enter" style={{ width: "100%", maxWidth: "420px", background: "var(--glass-bg)", backdropFilter: "blur(20px)", padding: "40px", borderRadius: "24px", border: "1px solid var(--glass-border)", boxShadow: "0 25px 50px -12px rgba(0,0,0,0.5), inset 0 1px 0 var(--glass-border)" }}>

              {/* Logo */}
              <div style={{ display: "flex", alignItems: "center", gap: "12px", marginBottom: "40px" }}>
                <div style={{ width: "38px", height: "38px", borderRadius: "9px", background: "linear-gradient(135deg, oklch(0.80 0.155 82) 0%, oklch(0.70 0.15 82) 100%)", display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0 }}>
                  <svg width="19" height="19" viewBox="0 0 24 24" fill="none"><path d="M7 5h10M7 19h10M12 5v14" stroke="var(--primary-foreground)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"/></svg>
                </div>
                <div>
                  <span style={{ fontFamily: "'Playfair Display', serif", fontWeight: 700, fontSize: "17px", color: "var(--foreground)" }}>Intrynsic</span>
                </div>
                {/* Step indicator */}
                <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: "6px" }}>
                  {[1, 2, 3].map((n) => (
                    <div key={n} style={{ width: n === step ? "20px" : "6px", height: "6px", borderRadius: "99px", background: n <= step ? "oklch(0.80 0.155 82)" : "oklch(0.80 0.155 82 / 0.15)", transition: "all 0.35s cubic-bezier(0.4,0,0.2,1)" }} />
                  ))}
                </div>
              </div>

              {/* Progress bar */}
              <div style={{ height: "2px", background: "oklch(0.80 0.155 82 / 0.08)", borderRadius: "99px", marginBottom: "36px", overflow: "hidden" }}>
                <div style={{ height: "100%", width: step === 1 ? "33%" : step === 2 ? "66%" : "100%", background: "linear-gradient(90deg, oklch(0.80 0.155 82), #8a9870)", borderRadius: "99px", transition: "width 0.5s cubic-bezier(0.4,0,0.2,1)" }} />
              </div>

              {/* Error banner */}
              {error && (
                <div style={{ marginBottom: "16px", padding: "11px 14px", borderRadius: "8px", border: "1px solid rgba(185,78,78,0.35)", background: "rgba(185,78,78,0.08)", display: "flex", alignItems: "flex-start", gap: "10px" }}>
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#b86b6b" strokeWidth="2" style={{ flexShrink: 0, marginTop: "1px" }}><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
                  <span style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "12px", color: "#b86b6b", lineHeight: 1.5 }}>{error}</span>
                  <button type="button" onClick={() => setError(null)} style={{ marginLeft: "auto", background: "none", border: "none", cursor: "pointer", color: "#b86b6b", padding: "0" }}>✕</button>
                </div>
              )}

              {/* Step content */}
              <div key={step} className="step-content">
                <div style={{ marginBottom: "28px" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "10px" }}>
                    <div style={{ width: "4px", height: "4px", borderRadius: "50%", background: "oklch(0.80 0.155 82)" }} />
                    <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "9px", color: "var(--muted-foreground)", letterSpacing: "0.3em", textTransform: "uppercase" }}>
                      {step === 1 ? "Step 1 of 3 — Your Details" : step === 2 ? "Step 2 of 3 — Your Plan" : "Step 3 of 3 — Verify"}
                    </span>
                  </div>
                  <h2 style={{ fontFamily: "'Playfair Display', serif", fontSize: "30px", fontWeight: 700, color: "var(--foreground)", lineHeight: 1.15, marginBottom: "8px" }}>
                    {step === 1 ? "Create your account." : step === 2 ? "Choose your tier." : "Verify your account."}
                  </h2>
                  <p style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "13px", color: "var(--muted-foreground)" }}>
                    {step === 1 ? "Join 50,000+ investors using Intrynsic." : step === 2 ? "You can upgrade or downgrade anytime." : `Enter the 6-digit code sent to your ${authType === "email" ? "email" : "phone"}.`}
                  </p>
                </div>

                {step === 1 ? (
                  /* ────── STEP 1 ────── */
                  <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
                    {/* Full Name */}
                    <div>
                      <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>Full Name</label>
                      <div style={{ position: "relative" }}>
                        <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.55 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.80 0.155 82)" strokeWidth="1.5">
                          <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>
                        </svg>
                        <input type="text" placeholder="Rahul Mehta" value={form.name}
                          onChange={(e) => setForm({ ...form, name: e.target.value })}
                          onFocus={() => setFocused("name")} onBlur={() => setFocused(null)}
                          style={inputStyle("name")} required />
                      </div>
                    </div>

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

                    {/* Email or Phone Input */}
                    {authType === "email" ? (
                      <div>
                        <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>Email</label>
                        <div style={{ position: "relative" }}>
                          <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.55 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.80 0.155 82)" strokeWidth="1.5">
                            <path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/>
                          </svg>
                          <input type="email" placeholder="name@example.com" value={form.email}
                            onChange={(e) => setForm({ ...form, email: e.target.value })}
                            onFocus={() => setFocused("email")} onBlur={() => setFocused(null)}
                            style={inputStyle("email")} required />
                        </div>
                      </div>
                    ) : (
                      <div>
                        <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>Phone Number</label>
                        <div style={{ position: "relative" }}>
                          <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.55 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.80 0.155 82)" strokeWidth="1.5">
                            <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/>
                          </svg>
                          <input type="tel" placeholder="+919876543210" value={form.phone}
                            onChange={(e) => setForm({ ...form, phone: normalizeIndianPhone(e.target.value) })}
                            onFocus={() => setFocused("phone")} onBlur={() => setFocused(null)}
                            style={inputStyle("phone")} required />
                        </div>
                      </div>
                    )}

                    {/* Password (Only if Email auth) */}
                    {authType === "email" && (
                      <div>
                        <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>Password</label>
                        <div style={{ position: "relative" }}>
                          <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.55 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.80 0.155 82)" strokeWidth="1.5">
                            <rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>
                          </svg>
                          <input type={showPw ? "text" : "password"} placeholder="Create a strong password" value={form.password}
                            onChange={(e) => setForm({ ...form, password: e.target.value })}
                            onFocus={() => setFocused("password")} onBlur={() => setFocused(null)}
                            style={{ ...inputStyle("password"), paddingRight: "42px" }} required={authType === "email"} />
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

                        {form.password && (
                          <div style={{ marginTop: "8px" }}>
                            <div style={{ display: "flex", gap: "3px", marginBottom: "5px" }}>
                              {[1, 2, 3, 4].map((lvl) => (
                                <div key={lvl} style={{ flex: 1, height: "2px", borderRadius: "99px", background: strength >= lvl ? STRENGTH_COLORS[strength] : "oklch(0.80 0.155 82 / 0.08)", transition: "background 0.3s" }} />
                              ))}
                            </div>
                            <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "10px", color: STRENGTH_COLORS[strength] }}>{STRENGTH_LABELS[strength]} password</span>
                          </div>
                        )}
                      </div>
                    )}

                    {/* Terms */}
                    <label style={{ display: "flex", alignItems: "flex-start", gap: "10px", cursor: "pointer", userSelect: "none" }}>
                      <div onClick={() => setForm({ ...form, agree: !form.agree })}
                        style={{ width: "16px", height: "16px", borderRadius: "4px", border: `1px solid ${form.agree ? "oklch(0.80 0.155 82 / 0.45)" : "var(--glass-border)"}`, background: form.agree ? "oklch(0.80 0.155 82 / 0.12)" : "transparent", display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0, transition: "all 0.2s", cursor: "pointer", marginTop: "1px" }}>
                        {form.agree && (
                          <svg width="9" height="9" viewBox="0 0 12 12" fill="none" stroke="oklch(0.80 0.155 82)" strokeWidth="2.5" style={{ animation: "checkPop 0.25s cubic-bezier(0.34,1.56,0.64,1) both" }}>
                            <polyline points="2,6 5,9 10,3"/>
                          </svg>
                        )}
                      </div>
                      <span style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "12px", color: "var(--muted-foreground)", lineHeight: 1.6 }}>
                        I agree to the{" "}
                        <Link href="/terms" style={{ color: "oklch(0.80 0.155 82)", textDecoration: "none" }}>Terms of Service</Link>
                        {" "}and{" "}
                        <Link href="/privacy" style={{ color: "oklch(0.80 0.155 82)", textDecoration: "none" }}>Privacy Policy</Link>
                      </span>
                    </label>

                    <button type="submit" className="submit-btn" disabled={!form.agree} style={{ marginTop: "6px" }}>
                      <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "10px" }}>
                        Continue to Plan Selection
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
                      </span>
                    </button>
                  </form>
                ) : step === 2 ? (
                  /* ────── STEP 2 ────── */
                  <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
                    {PLANS.map((p) => (
                      <div key={p.id} className={`plan-card ${plan === p.id ? "active-plan" : ""}`} onClick={() => setPlan(p.id)}>
                        {p.tag && (
                          <div style={{ position: "absolute", top: "-1px", right: "16px", fontFamily: "'DM Mono', monospace", fontSize: "9px", fontWeight: 600, color: "var(--primary-foreground)", background: "oklch(0.80 0.155 82)", padding: "3px 10px", letterSpacing: "0.1em", textTransform: "uppercase", borderRadius: "0 0 6px 6px" }}>
                            {p.tag}
                          </div>
                        )}
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: "12px" }}>
                          <div>
                            <div style={{ fontFamily: "'Playfair Display', serif", fontSize: "16px", fontWeight: 700, color: "var(--foreground)", marginBottom: "3px" }}>{p.id}</div>
                            <div style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "11px", color: "var(--muted-foreground)" }}>{p.desc}</div>
                          </div>
                          <div style={{ textAlign: "right" }}>
                            <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "20px", fontWeight: 600, color: p.accent }}>{p.price}</span>
                            <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)" }}>{p.period}</span>
                          </div>
                        </div>
                        <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
                          {p.features.map((f) => (
                            <div key={f} style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                              <svg width="10" height="10" viewBox="0 0 12 12" fill="none" stroke={p.accent} strokeWidth="2.5">
                                <polyline points="2,6 5,9 10,3"/>
                              </svg>
                              <span style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "12px", color: "var(--muted-foreground)" }}>{f}</span>
                            </div>
                          ))}
                        </div>
                        {/* Selection indicator */}
                        <div style={{ position: "absolute", top: "16px", right: p.tag ? "16px" : "16px", marginTop: p.tag ? "20px" : "0" }}>
                          <div style={{ width: "18px", height: "18px", borderRadius: "50%", border: `1.5px solid ${plan === p.id ? p.accent : "var(--glass-border)"}`, background: plan === p.id ? `oklch(0.80 0.155 82 / 0.1)` : "transparent", display: "flex", alignItems: "center", justifyContent: "center", transition: "all 0.2s" }}>
                            {plan === p.id && <div style={{ width: "8px", height: "8px", borderRadius: "50%", background: p.accent }} />}
                          </div>
                        </div>
                      </div>
                    ))}

                    <div style={{ display: "flex", gap: "10px", marginTop: "6px" }}>
                      <button type="button" className="ghost-btn" onClick={() => setStep(1)}>← Back</button>
                      <button type="submit" className="submit-btn" disabled={loading} style={{ flex: 1 }}>
                        {loading
                          ? <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "8px" }}>
                              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ animation: "spin 1s linear infinite" }}><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>
                              Creating Account…
                            </span>
                          : <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "8px" }}>
                              Create Account
                              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
                            </span>
                        }
                      </button>
                    </div>
                  </form>
                ) : (
                  /* ────── STEP 3 ────── */
                  <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
                    <div>
                      <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>One-Time Password</label>
                      <div style={{ position: "relative" }}>
                        <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.55 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.80 0.155 82)" strokeWidth="1.5">
                          <rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>
                        </svg>
                        <input type="text" placeholder="123456" value={otp}
                          onChange={(e) => setOtp(e.target.value)}
                          onFocus={() => setFocused("otp")} onBlur={() => setFocused(null)}
                          style={{...inputStyle("otp"), letterSpacing: "0.5em", textAlign: "center"}} required maxLength={6} />
                      </div>
                    </div>
                    <button type="submit" className="submit-btn" disabled={loading || otp.length < 6} style={{ marginTop: "6px" }}>
                      <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "10px" }}>
                        {loading ? "Verifying…" : "Verify & Access Dashboard"}
                        {!loading && <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>}
                      </span>
                    </button>

                    {/* Resend OTP */}
                    <div style={{ textAlign: "center", marginTop: "14px" }}>
                      <span style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "12px", color: "#71717a" }}>
                        Didn't receive it?{" "}
                      </span>
                      <button
                        type="button"
                        onClick={handleResend}
                        disabled={resendCooldown > 0 || loading}
                        style={{ background: "none", border: "none", cursor: resendCooldown > 0 ? "not-allowed" : "pointer", fontFamily: "'DM Sans', sans-serif", fontSize: "12px", fontWeight: 600, color: resendCooldown > 0 ? "#52525b" : "oklch(0.80 0.155 82)", padding: 0, transition: "opacity 0.2s" }}
                      >
                        {resendCooldown > 0 ? `Resend in ${resendCooldown}s` : "Resend code"}
                      </button>
                    </div>
                  </form>
                )}
              </div>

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
              <p style={{ textAlign: "center", fontFamily: "'DM Sans', sans-serif", fontSize: "12px", color: "var(--muted-foreground)", marginTop: "24px" }}>
                Already have an account?{" "}
                <Link href="/login" style={{ color: "oklch(0.80 0.155 82)", textDecoration: "none", fontWeight: 600 }}
                  onMouseEnter={(e) => (e.currentTarget.style.opacity = "0.75")}
                  onMouseLeave={(e) => (e.currentTarget.style.opacity = "1")}>
                  Sign in →
                </Link>
              </p>
            </div>
          </div>

          {/* Right — showcase (desktop only) */}
          <div className="panel-enter" style={{ flex: 1, maxWidth: "550px", flexDirection: "column", justifyContent: "center", padding: "60px 40px" }} id="right-showcase">
            <style>{`@media(max-width:900px){#right-showcase{display:none !important;}}`}</style>

            {/* Headline */}
            <div style={{ marginBottom: "56px" }}>
              <div style={{ display: "inline-flex", alignItems: "center", gap: "8px", marginBottom: "24px", background: "oklch(0.80 0.155 82 / 0.06)", border: "1px solid oklch(0.80 0.155 82 / 0.12)", borderRadius: "99px", padding: "6px 14px" }}>
                <div style={{ width: "5px", height: "5px", borderRadius: "50%", background: "#6ea87e", animation: "pulse 2s ease-in-out infinite" }} />
                <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--foreground)", letterSpacing: "0.2em" }}>Market Intelligence Platform</span>
              </div>
              <h2 style={{ fontFamily: "'Playfair Display', serif", fontSize: "48px", fontWeight: 700, lineHeight: 1.08, color: "var(--foreground)", marginBottom: "18px" }}>
                Invest with<br />
                <span style={{ fontStyle: "italic", color: "oklch(0.80 0.155 82)" }}>conviction.</span>
              </h2>
              <p style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "15px", color: "var(--muted-foreground)", lineHeight: 1.75, maxWidth: "380px" }}>
                Deep fundamental research for Indian equities — DCF valuations, screening, and the reasoning behind every number. Anything you want, everything you need.
              </p>
            </div>

            {/* Feature highlights */}
            <div style={{ display: "flex", flexDirection: "column", gap: "1px", marginBottom: "52px" }}>
              {[
                { icon: "M9 19v-6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v6a2 2 0 0 1 2 2h2a2 2 0 0 0 2-2zm0 0V9a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v10m-6 0a2 2 0 0 0 2 2h2a2 2 0 0 0 2-2m0 0V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-2a2 2 0 0 1-2-2z", title: "Intrinsic Value Engine", desc: "DCF, DDM & relative valuation across 5,000+ NSE & BSE stocks" },
                { icon: "M13 10V3L4 14h7v7l9-11h-7z", title: "Fundamental Deep-Dives", desc: "Annual reports, concalls & filings, distilled into clear insight" },
                { icon: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z", title: "Privacy-First", desc: "Local-first analysis — your portfolio data stays yours" },
              ].map((feat, i) => (
                <div key={feat.title} style={{ display: "flex", gap: "16px", padding: "18px", borderRadius: "10px", transition: "all 0.2s", cursor: "default" }}
                  onMouseEnter={(e) => { e.currentTarget.style.background = "oklch(0.80 0.155 82 / 0.04)"; }}
                  onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}>
                  <div style={{ width: "40px", height: "40px", borderRadius: "9px", background: "oklch(0.80 0.155 82 / 0.08)", border: "1px solid oklch(0.80 0.155 82 / 0.12)", display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0, color: "oklch(0.80 0.155 82)" }}>
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"><path d={feat.icon}/></svg>
                  </div>
                  <div>
                    <div style={{ fontFamily: "'DM Sans', sans-serif", fontWeight: 600, fontSize: "14px", color: "var(--foreground)", marginBottom: "4px" }}>{feat.title}</div>
                    <div style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "12px", color: "var(--muted-foreground)", lineHeight: 1.6 }}>{feat.desc}</div>
                  </div>
                </div>
              ))}
            </div>

            {/* Social proof */}
            <div style={{ borderTop: "1px solid oklch(0.80 0.155 82 / 0.06)", paddingTop: "28px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "14px", marginBottom: "16px" }}>
                {/* Avatar stack */}
                <div style={{ display: "flex" }}>
                  {["#3a4030", "#304040", "#403028", "#304038"].map((bg, i) => (
                    <div key={i} style={{ width: "32px", height: "32px", borderRadius: "50%", background: bg, border: "2px solid var(--background)", marginLeft: i > 0 ? "-10px" : "0", display: "flex", alignItems: "center", justifyContent: "center" }}>
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.80 0.155 82 / 0.5)" strokeWidth="1.5"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>
                    </div>
                  ))}
                </div>
                <div>
                  <div style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "13px", color: "var(--foreground)" }}>
                    <span style={{ color: "oklch(0.80 0.155 82)", fontWeight: 600 }}>50,000+</span> investors joined this month
                  </div>
                </div>
              </div>
              <p style={{ fontFamily: "'Playfair Display', serif", fontSize: "13px", fontStyle: "italic", color: "var(--muted-foreground)", lineHeight: 1.7 }}>
                "The signal accuracy and depth of analysis rivals what we use internally at the desk."
              </p>
              <div style={{ fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "var(--muted-foreground)", marginTop: "6px", letterSpacing: "0.1em" }}>— Senior Analyst, NSE Member Firm</div>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}

