"use client";

import { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import Script from "next/script";
import { safeJson, friendlyMessage, toUserMessage } from "@/lib/http";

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

      // ── subtle grid ──
      ctx.strokeStyle = "rgba(180,160,100,0.035)";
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

      drawLine(series1, "oklch(0.72 0.19 160 / 0.0)", "oklch(0.72 0.19 160 / 0.6)", "oklch(0.72 0.19 160 / 0.04)", 0);
      drawLine(series2, "rgba(150,180,220,0.0)", "rgba(150,180,220,0.5)", "rgba(150,180,220,0.03)", 120);

      // fade edges
      const lGrad = ctx.createLinearGradient(0, 0, w * 0.25, 0);
      lGrad.addColorStop(0, "rgba(9,10,14,1)");
      lGrad.addColorStop(1, "rgba(9,10,14,0)");
      ctx.fillStyle = lGrad; ctx.fillRect(0, 0, w * 0.25, h);

      const rGrad = ctx.createLinearGradient(w * 0.75, 0, w, 0);
      rGrad.addColorStop(0, "rgba(9,10,14,0)");
      rGrad.addColorStop(1, "rgba(9,10,14,1)");
      ctx.fillStyle = rGrad; ctx.fillRect(w * 0.75, 0, w * 0.25, h);

      const bGrad = ctx.createLinearGradient(0, h * 0.7, 0, h);
      bGrad.addColorStop(0, "rgba(9,10,14,0)");
      bGrad.addColorStop(1, "rgba(9,10,14,1)");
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
    <div style={{ overflow: "hidden", borderBottom: "1px solid oklch(0.72 0.19 160 / 0.1)", background: "rgba(9,10,14,0.95)" }}>
      <div style={{ display: "flex", animation: "ticker 35s linear infinite", whiteSpace: "nowrap", padding: "7px 0" }}>
        {[...TICKS, ...TICKS, ...TICKS].map((t, i) => (
          <span key={i} style={{ display: "inline-flex", alignItems: "center", gap: "10px", padding: "0 28px", fontFamily: "'DM Mono', monospace", fontSize: "11px", letterSpacing: "0.06em" }}>
            <span style={{ color: "oklch(0.72 0.19 160)", fontWeight: 600 }}>{t.s}</span>
            <span style={{ color: "#a1a1aa" }}>{t.v}</span>
            <span style={{ color: t.up ? "#6ea87e" : "#b86b6b" }}>{t.c}</span>
            <span style={{ color: "#2a2a2a" }}>|</span>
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
    { label: "Assets Tracked", value: "₹2.4T+", sub: "Total AUM on platform" },
    { label: "Accuracy Rate", value: "94.2%", sub: "AI signal precision" },
    { label: "Live Instruments", value: "5,200+", sub: "Equities, F&O, ETFs" },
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
        <div style={{ width: "44px", height: "44px", borderRadius: "10px", background: "linear-gradient(135deg, oklch(0.72 0.19 160) 0%, oklch(0.65 0.19 160) 100%)", display: "flex", alignItems: "center", justifyContent: "center" }}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
            <path d="M3 18L8 13L12 16L17 10L21 13" stroke="#09100e" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"/>
          </svg>
        </div>
        <div>
          <div style={{ fontFamily: "'Playfair Display', serif", fontSize: "22px", fontWeight: 700, color: "#ffffff", letterSpacing: "0.02em" }}>ERA AI</div>
          <div style={{ fontFamily: "'DM Mono', monospace", fontSize: "9px", color: "#a1a1aa", letterSpacing: "0.3em", textTransform: "uppercase", marginTop: "2px" }}>Institutional Grade</div>
        </div>
      </div>

      {/* Headline */}
      <div style={{ marginBottom: "52px" }}>
        <h1 style={{ fontFamily: "'Playfair Display', serif", fontSize: "52px", fontWeight: 700, lineHeight: 1.05, letterSpacing: "-0.01em", color: "#ffffff", margin: "0 0 20px" }}>
          Where Capital<br />
          <span style={{ color: "oklch(0.72 0.19 160)", fontStyle: "italic" }}>Meets Clarity.</span>
        </h1>
        <p style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "15px", lineHeight: 1.75, color: "#a1a1aa", maxWidth: "360px", margin: 0 }}>
          Institutional-grade analytics, AI-powered signals, and real-time intelligence — built for the serious investor.
        </p>
      </div>

      {/* Stats */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: "1px", background: "oklch(0.72 0.19 160 / 0.08)", borderRadius: "12px", overflow: "hidden", border: "1px solid oklch(0.72 0.19 160 / 0.08)", marginBottom: "52px" }}>
        {stats.map((s) => (
          <div key={s.label} style={{ background: "#09100e", padding: "16px", textAlign: "center" }}>
            <div style={{ fontFamily: "'DM Mono', monospace", fontSize: "18px", fontWeight: 600, color: "oklch(0.72 0.19 160)", marginBottom: "4px" }}>{s.value}</div>
            <div style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "10px", fontWeight: 600, color: "#a1a1aa", letterSpacing: "0.04em", textTransform: "uppercase", marginBottom: "2px" }}>{s.label}</div>
            <div style={{ fontFamily: "'DM Mono', monospace", fontSize: "9px", color: "#71717a" }}>{s.sub}</div>
          </div>
        ))}
      </div>

      {/* Quote / trust */}
      <div style={{ borderLeft: "2px solid oklch(0.72 0.19 160 / 0.25)", paddingLeft: "20px" }}>
        <p style={{ fontFamily: "'Playfair Display', serif", fontSize: "14px", fontStyle: "italic", color: "#a1a1aa", lineHeight: 1.7, margin: "0 0 8px" }}>
          "ERA's signals outperformed our legacy research desk by 23% in the first quarter."
        </p>
        <div style={{ fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "#71717a", letterSpacing: "0.1em" }}>— Portfolio Director, Tier-1 Indian MF</div>
      </div>

      {/* Trust logos */}
      <div style={{ marginTop: "48px", paddingTop: "28px", borderTop: "1px solid oklch(0.72 0.19 160 / 0.06)" }}>
        <div style={{ fontFamily: "'DM Mono', monospace", fontSize: "9px", color: "#52525b", letterSpacing: "0.25em", textTransform: "uppercase", marginBottom: "16px" }}>Trusted by professionals at</div>
        <div style={{ display: "flex", gap: "32px", alignItems: "center" }}>
          {["HDFC AMC", "Zerodha", "Kotak", "Groww", "ICICI Direct"].map((b) => (
            <span key={b} style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "13px", fontWeight: 600, color: "#52525b", letterSpacing: "-0.01em" }}>{b}</span>
          ))}
        </div>
      </div>
    </div>
  );
}

/* ─────────────────────────────────────────────
   MAIN LOGIN PAGE
───────────────────────────────────────────── */
export default function ForgotPasswordPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [authType, setAuthType] = useState<"email" | "phone">("email");
  const [step, setStep] = useState(1);
  const [otp, setOtp] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [loading, setLoading] = useState(false);
  const [focused, setFocused] = useState<string | null>(null);
  const [mounted, setMounted] = useState(false);

  useEffect(() => { setTimeout(() => setMounted(true), 80); }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      const contact = authType === "email" ? email : phone;
      if (step === 1) {
        const res = await fetch("/api/auth/forgot-password", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ contact, type: authType })
        });
        const data = await safeJson(res);
        if (!res.ok) throw new Error(friendlyMessage(res.status, data, "Couldn't send the reset code. Please try again."));

        setStep(2);
      } else if (step === 2) {
        const res = await fetch("/api/auth/reset-password", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ contact, type: authType, token: otp, new_password: newPassword })
        });
        const data = await safeJson(res);
        if (!res.ok) throw new Error(friendlyMessage(res.status, data, "That code didn't work or the reset failed. Please try again."));

        alert("Password reset successfully! Please log in.");
        router.push("/login");
      }
    } catch (err: any) {
      alert(toUserMessage(err));
    } finally { setLoading(false); }
  };



  const inputStyle = (name: string) => ({
    width: "100%",
    background: focused === name ? "oklch(0.72 0.19 160 / 0.04)" : "rgba(255,255,255,0.02)",
    border: `1px solid ${focused === name ? "oklch(0.72 0.19 160 / 0.35)" : "rgba(255,255,255,0.06)"}`,
    borderRadius: "8px",
    padding: "13px 16px 13px 42px",
    fontFamily: "'DM Mono', monospace",
    fontSize: "13px",
    color: "#ffffff",
    outline: "none",
    transition: "all 0.2s",
    caretColor: "oklch(0.72 0.19 160)",
    boxShadow: focused === name ? "0 0 0 3px oklch(0.72 0.19 160 / 0.06), 0 0 15px oklch(0.72 0.19 160 / 0.06)" : "none",
  } as React.CSSProperties);

  return (
    <>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@0,700;1,400;1,700&family=DM+Sans:wght@400;500;600&family=DM+Mono:wght@400;500;600&display=swap');
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body { background: #09100e; color: #ffffff; }
        ::placeholder { color: rgba(160,150,120,0.3) !important; }
        @keyframes ticker { from { transform: translateX(0); } to { transform: translateX(-33.333%); } }
        @keyframes pulse { 0%,100% { opacity:0.7; } 50% { opacity:1; } }
        @keyframes fadeUp { from { opacity:0; transform:translateY(20px); } to { opacity:1; transform:translateY(0); } }
        @keyframes fadeRight { from { opacity:0; transform:translateX(-20px); } to { opacity:1; transform:translateX(0); } }
        @keyframes spin { to { transform: rotate(360deg); } }
        @keyframes shimmer { from { background-position: -200% 0; } to { background-position: 200% 0; } }
        .form-enter { animation: fadeUp 0.65s cubic-bezier(0.16,1,0.3,1) both 0.1s; }
        .panel-enter { animation: fadeRight 0.65s cubic-bezier(0.16,1,0.3,1) both; }
        .divider { height:1px; background: linear-gradient(90deg, transparent, oklch(0.72 0.19 160 / 0.12), transparent); }
        .social-btn { background: rgba(255,255,255,0.02); border: 1px solid rgba(255,255,255,0.06); color: #d4d4d8; border-radius: 8px; padding: 12px; cursor: pointer; display:flex; align-items:center; justify-content:center; gap:8px; font-family:'DM Sans',sans-serif; font-size:13px; font-weight:500; transition:all 0.2s; width:100%; }
        .social-btn:hover { background: oklch(0.72 0.19 160 / 0.05); border-color: oklch(0.72 0.19 160 / 0.2); color: oklch(0.80 0.19 160); }
        .submit-btn { width:100%; background: linear-gradient(135deg, oklch(0.72 0.19 160) 0%, oklch(0.80 0.19 160) 100%); border:none; color:#09100e; border-radius:8px; padding:14px 24px; font-family:'DM Sans',sans-serif; font-weight:700; font-size:13px; letter-spacing:0.08em; text-transform:uppercase; cursor:pointer; transition:all 0.25s; position:relative; overflow:hidden; }
        .submit-btn:hover:not(:disabled) { transform:translateY(-1px); box-shadow:0 8px 32px oklch(0.72 0.19 160 / 0.25); }
        .submit-btn:active:not(:disabled) { transform:translateY(0); }
        .submit-btn:disabled { opacity:0.5; cursor:not-allowed; }
        .submit-btn::after { content:''; position:absolute; inset:0; background:linear-gradient(90deg, transparent 0%, rgba(255,255,255,0.15) 50%, transparent 100%); background-size:200% 100%; opacity:0; transition:opacity 0.3s; }
        .submit-btn:hover::after { opacity:1; animation: shimmer 1.2s infinite; }
        input:-webkit-autofill { -webkit-box-shadow: 0 0 0 100px #0e1510 inset !important; -webkit-text-fill-color: #ffffff !important; }
      `}</style>

      <div style={{ minHeight: "100vh", background: "#09100e", display: "flex", flexDirection: "column", position: "relative", overflow: "hidden" }}>
        {/* Back Button */}
        <Link href="/" className="back-btn" style={{ position: "absolute", top: "24px", left: "24px", zIndex: 50, display: "flex", alignItems: "center", gap: "8px", color: "#a1a1aa", textDecoration: "none", fontFamily: "'DM Sans', sans-serif", fontSize: "14px", fontWeight: 500, transition: "color 0.2s" }}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m12 19-7-7 7-7"/><path d="M19 12H5"/></svg>
          <span>Back to Home</span>
        </Link>
        <style>{`.back-btn:hover { color: #ffffff !important; }`}</style>
        {/* Background canvas */}
        <div style={{ position: "absolute", inset: 0, zIndex: 0 }}>
          <MarketCanvas />
        </div>

        {/* Top vignette */}
        <div style={{ position: "absolute", top: 0, left: 0, right: 0, height: "160px", background: "linear-gradient(to bottom, #09100e, transparent)", zIndex: 1, pointerEvents: "none" }} />

        {/* Ticker */}
        <div style={{ position: "relative", zIndex: 10 }}>
          <Ticker />
        </div>

        {/* Horizontal rule with logo center */}
        <div style={{ position: "absolute", top: 0, left: 0, right: 0, height: "1px", background: "oklch(0.72 0.19 160 / 0.06)", zIndex: 5 }} />

        {/* Main layout */}
        <div style={{ flex: 1, display: "flex", justifyContent: "center", position: "relative", zIndex: 10, maxWidth: "1100px", margin: "0 auto", width: "100%" }}>
          {/* Left panel — hidden on mobile */}
          <div className="panel-enter" style={{ flex: 1, maxWidth: "550px", position: "relative", borderRight: "1px solid oklch(0.72 0.19 160 / 0.06)" }} id="showcase">
            <style>{`@media(max-width:900px){#showcase{display:none;}}`}</style>
            <ShowcasePanel />
          </div>

          {/* Right panel — form */}
          <div style={{ width: "100%", maxWidth: "480px", flexShrink: 0, display: "flex", alignItems: "center", justifyContent: "center", padding: "48px 32px" }}>
            <div className="form-enter" style={{ width: "100%", maxWidth: "420px", background: "rgba(0,0,0,0.45)", backdropFilter: "blur(20px)", padding: "40px", borderRadius: "24px", border: "1px solid rgba(255,255,255,0.08)", boxShadow: "0 25px 50px -12px rgba(0,0,0,0.5), inset 0 1px 0 rgba(255,255,255,0.1)" }}>
              {/* Mobile logo */}
              <div style={{ display: "none", marginBottom: "32px" }} id="mobile-logo">
                <style>{`@media(max-width:900px){#mobile-logo{display:flex;align-items:center;gap:12px;}}`}</style>
                <div style={{ width: "36px", height: "36px", borderRadius: "8px", background: "linear-gradient(135deg, oklch(0.72 0.19 160), oklch(0.65 0.19 160))", display: "flex", alignItems: "center", justifyContent: "center" }}>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none"><path d="M3 18L8 13L12 16L17 10L21 13" stroke="#09100e" strokeWidth="2.5" strokeLinecap="round"/></svg>
                </div>
                <span style={{ fontFamily: "'Playfair Display', serif", fontWeight: 700, fontSize: "18px", color: "#ffffff" }}>ERA AI</span>
              </div>

              {/* Form header */}
              <div style={{ marginBottom: "36px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "14px" }}>
                  <div style={{ width: "4px", height: "4px", borderRadius: "50%", background: "oklch(0.72 0.19 160)" }} />
                  <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "9px", color: "#a1a1aa", letterSpacing: "0.3em", textTransform: "uppercase" }}>Secure Access</span>
                </div>
                <h2 style={{ fontFamily: "'Playfair Display', serif", fontSize: "32px", fontWeight: 700, color: "#ffffff", lineHeight: 1.15, marginBottom: "10px" }}>
                  {step === 1 ? "Recover Access." : "Reset Password."}
                </h2>
                <p style={{ fontFamily: "'DM Sans', sans-serif", fontSize: "14px", color: "#a1a1aa" }}>
                  {step === 1 ? "Enter your registered email or phone number to receive a secure code." : "Enter the 6-digit code and choose a new password."}
                </p>
              </div>

              {step === 1 ? (
                <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
                  {/* Auth Type Toggle */}
                  <div style={{ display: "flex", background: "rgba(255,255,255,0.02)", borderRadius: "8px", padding: "4px", border: "1px solid rgba(255,255,255,0.06)", marginBottom: "8px" }}>
                    <button type="button" onClick={() => setAuthType("email")}
                      style={{ flex: 1, padding: "8px", borderRadius: "6px", border: "none", background: authType === "email" ? "oklch(0.72 0.19 160 / 0.1)" : "transparent", color: authType === "email" ? "oklch(0.72 0.19 160)" : "#a1a1aa", fontFamily: "'DM Sans', sans-serif", fontSize: "12px", fontWeight: 600, cursor: "pointer", transition: "all 0.2s" }}>
                      Email
                    </button>
                    <button type="button" onClick={() => setAuthType("phone")}
                      style={{ flex: 1, padding: "8px", borderRadius: "6px", border: "none", background: authType === "phone" ? "oklch(0.72 0.19 160 / 0.1)" : "transparent", color: authType === "phone" ? "oklch(0.72 0.19 160)" : "#a1a1aa", fontFamily: "'DM Sans', sans-serif", fontSize: "12px", fontWeight: 600, cursor: "pointer", transition: "all 0.2s" }}>
                      Phone
                    </button>
                  </div>

                  {/* Email or Phone */}
                  {authType === "email" ? (
                    <div>
                      <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "#a1a1aa", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>Email</label>
                      <div style={{ position: "relative" }}>
                        <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.3 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.72 0.19 160)" strokeWidth="1.5">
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
                      <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "#a1a1aa", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>Phone Number</label>
                      <div style={{ position: "relative" }}>
                        <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.3 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.72 0.19 160)" strokeWidth="1.5">
                          <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/>
                        </svg>
                        <input type="tel" placeholder="+919876543210" value={phone}
                          onChange={(e) => setPhone(e.target.value)}
                          onFocus={() => setFocused("phone")} onBlur={() => setFocused(null)}
                          style={inputStyle("phone")} required />
                      </div>
                    </div>
                  )}



                <div style={{ marginTop: "6px" }}>
                  <button type="submit" className="submit-btn" disabled={loading}>
                    {loading
                      ? <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "10px" }}>
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ animation: "spin 1s linear infinite" }}><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>
                          Authenticating…
                        </span>
                      : <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "10px" }}>
                          Send Reset Code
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
                  <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "#a1a1aa", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>6-Digit OTP</label>
                  <div style={{ position: "relative" }}>
                    <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.3 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.72 0.19 160)" strokeWidth="1.5">
                      <rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>
                    </svg>
                    <input type="text" placeholder="123456" value={otp} maxLength={6}
                      onChange={(e) => setOtp(e.target.value.replace(/\D/g, ""))}
                      onFocus={() => setFocused("otp")} onBlur={() => setFocused(null)}
                      style={inputStyle("otp")} required />
                  </div>
                </div>

                <div>
                  <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "#a1a1aa", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>New Password</label>
                  <div style={{ position: "relative" }}>
                    <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.3 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.72 0.19 160)" strokeWidth="1.5">
                      <rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>
                    </svg>
                    <input
                      type={showPw ? "text" : "password"} placeholder="••••••••••••" value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                      onFocus={() => setFocused("newPassword")}
                      onBlur={() => setFocused(null)}
                      style={{ ...inputStyle("newPassword"), paddingRight: "42px" }} required
                    />
                    <button type="button" onClick={() => setShowPw(!showPw)}
                      style={{ position: "absolute", right: "14px", top: "50%", transform: "translateY(-50%)", background: "none", border: "none", cursor: "pointer", color: "#a1a1aa", transition: "color 0.2s", padding: "4px" }}
                      onMouseEnter={(e) => (e.currentTarget.style.color = "oklch(0.72 0.19 160)")}
                      onMouseLeave={(e) => (e.currentTarget.style.color = "#a1a1aa")}>
                      {showPw
                        ? <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><line x1="1" y1="1" x2="23" y2="23"/></svg>
                        : <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
                      }
                    </button>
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
                          Reset Password
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
                        </span>
                    }
                  </button>
                </div>
                <div style={{ textAlign: "center", marginTop: "12px" }}>
                  <button type="button" onClick={() => setStep(1)} style={{ background: "none", border: "none", color: "#a1a1aa", fontSize: "12px", cursor: "pointer", textDecoration: "underline", fontFamily: "'DM Sans', sans-serif" }}>
                    Change recovery method
                  </button>
                </div>
              </form>
              )}



              {/* Footer */}
              <p style={{ textAlign: "center", fontFamily: "'DM Sans', sans-serif", fontSize: "12px", color: "#71717a", marginTop: "28px" }}>
                New to ERA?{" "}
                <Link href="/signup" style={{ color: "oklch(0.72 0.19 160)", textDecoration: "none", fontWeight: 600 }}
                  onMouseEnter={(e) => (e.currentTarget.style.opacity = "0.75")}
                  onMouseLeave={(e) => (e.currentTarget.style.opacity = "1")}>
                  Create your account →
                </Link>
              </p>

              {/* Security note */}
              <div style={{ marginTop: "24px", display: "flex", alignItems: "center", justifyContent: "center", gap: "8px" }}>
                <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="#52525b" strokeWidth="1.5"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
                <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "#52525b", letterSpacing: "0.1em" }}>256-bit encrypted · SOC 2 certified</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}