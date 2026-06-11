"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import {
  Brain,
  TrendingUp,
  Globe,
  Wallet,
  ArrowRight,
  Play,
  Menu,
  X,
  Activity,
  BarChart3,
  LineChart,
  Zap,
  FileText,
  Clock,
  Search,
  Mic,
  Bell,
  ShieldCheck,
  CheckCircle2,
  XCircle,
  ChevronDown,
  Upload,
  Sparkles,
  Target,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useState, useEffect } from "react";
import { ThemeToggle } from "@/components/theme-toggle";
import { BrandLogo } from "@/components/brand-logo";

// Animation variants
const fadeInUp = {
  initial: { opacity: 0, y: 30 },
  animate: { opacity: 1, y: 0 },
  transition: { duration: 0.6, ease: "easeOut" },
};

const staggerContainer = {
  animate: {
    transition: {
      staggerChildren: 0.1,
    },
  },
};

// Navigation Component
export function Navigation() {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [user, setUser] = useState<any>(null);

  useEffect(() => {
    const fetchUser = async () => {
      try {
        // Auth is the httpOnly era_session cookie (sent automatically, same-origin).
        const res = await fetch("/api/auth/me", { credentials: "include" });
        if (res.ok) {
          setUser(await res.json());
        }
      } catch (e) {}
    };
    fetchUser();
  }, []);

  return (
    <motion.nav
      initial={{ opacity: 0, y: -20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
      className="fixed top-0 left-0 right-0 z-50 glass"
    >
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="flex h-16 items-center justify-between">
          {/* Logo (shared single-source-of-truth mark) */}
          <Link href="/" className="hover:opacity-80 transition-opacity">
            <BrandLogo />
          </Link>

          {/* Desktop Nav Links */}
          <div className="hidden items-center gap-8 md:flex">
            {["Features", "How it Works", "Pricing", "Blog", "FAQ"].map((item) => (
              <Link
                key={item}
                href={`/${item.toLowerCase().replace(/ /g, "-")}`}
                className="text-sm text-muted-foreground transition-colors hover:text-foreground"
              >
                {item}
              </Link>
            ))}
          </div>

          {/* Desktop CTA Buttons */}
          <div className="hidden items-center gap-3 md:flex">
            <ThemeToggle variant="icon" />
            {user ? (
              <>
                <Link href="/dashboard/profile?from=home" className="flex items-center gap-2 mr-2 hover:opacity-80 transition-opacity">
                  <div className="flex h-9 w-9 items-center justify-center rounded-full bg-primary/20 text-primary font-bold text-sm border border-primary/30">
                    {user.name?.charAt(0).toUpperCase() || user.email?.charAt(0).toUpperCase() || user.phone?.charAt(0).toUpperCase() || "U"}
                  </div>
                  <div className="flex flex-col">
                    <span className="text-sm font-medium text-foreground">{user.name || "User"}</span>
                  </div>
                </Link>
                <Link href="/dashboard">
                  <Button className="bg-primary text-primary-foreground hover:bg-primary/90">
                    Dashboard
                  </Button>
                </Link>
              </>
            ) : (
              <>
                <Link href="/login">
                  <Button
                    variant="ghost"
                    className="text-muted-foreground hover:text-foreground"
                  >
                    Sign In
                  </Button>
                </Link>
                <Link href="/signup">
                  <Button className="bg-primary text-primary-foreground hover:bg-primary/90">
                    Get Started
                  </Button>
                </Link>
              </>
            )}
          </div>

          {/* Mobile actions: theme toggle + menu button */}
          <div className="flex items-center gap-2 md:hidden">
            <ThemeToggle variant="icon" />
            <button
              onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
              aria-label="Toggle mobile menu"
            >
              {mobileMenuOpen ? (
                <X className="h-6 w-6 text-foreground" />
              ) : (
                <Menu className="h-6 w-6 text-foreground" />
              )}
            </button>
          </div>
        </div>
      </div>

      {/* Mobile Menu */}
      {mobileMenuOpen && (
        <motion.div
          initial={{ opacity: 0, height: 0 }}
          animate={{ opacity: 1, height: "auto" }}
          exit={{ opacity: 0, height: 0 }}
          className="border-t border-border/50 bg-background/95 backdrop-blur-xl md:hidden"
        >
          <div className="space-y-4 px-4 py-6">
            {["Features", "How it Works", "Pricing", "Blog", "FAQ"].map((item) => (
              <Link
                key={item}
                href={`/${item.toLowerCase().replace(/ /g, "-")}`}
                className="block text-muted-foreground transition-colors hover:text-foreground"
              >
                {item}
              </Link>
            ))}
            <div className="flex flex-col gap-3 pt-4">
              {user ? (
                <>
                  <Link href="/dashboard/profile?from=home" className="flex items-center gap-3 mb-6 p-2 rounded-lg bg-primary/5 border border-primary/20" onClick={() => setMobileMenuOpen(false)}>
                    <div className="flex h-10 w-10 items-center justify-center rounded-full bg-primary/20 text-primary font-bold text-md border border-primary/30 shrink-0">
                      {user.name?.charAt(0).toUpperCase() || user.email?.charAt(0).toUpperCase() || user.phone?.charAt(0).toUpperCase() || "U"}
                    </div>
                    <div className="flex flex-col truncate">
                      <div className="text-sm font-medium text-foreground truncate">{user.name || "User"}</div>
                      <div className="text-xs text-muted-foreground truncate">{user.email || user.phone || ""}</div>
                    </div>
                  </Link>
                  <Link href="/dashboard" className="w-full">
                    <Button className="w-full bg-primary text-primary-foreground">
                      Dashboard
                    </Button>
                  </Link>
                </>
              ) : (
                <>
                  <Link href="/login" className="w-full">
                    <Button variant="outline" className="w-full">
                      Sign In
                    </Button>
                  </Link>
                  <Link href="/signup" className="w-full">
                    <Button className="w-full bg-primary text-primary-foreground">
                      Get Started
                    </Button>
                  </Link>
                </>
              )}
            </div>
          </div>
        </motion.div>
      )}
    </motion.nav>
  );
}

// Animated Grid Background Component
function AnimatedGridBackground() {
  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden">
      {/* Animated dot grid */}
      <div className="absolute inset-0 opacity-30">
        <svg className="h-full w-full">
          <defs>
            <pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse">
              <circle cx="20" cy="20" r="1" fill="currentColor" className="text-primary/40" />
            </pattern>
          </defs>
          <rect width="100%" height="100%" fill="url(#grid)" />
        </svg>
      </div>
      
      {/* Animated scan line — animate transform (GPU) not `top` (which forces layout each frame) */}
      <motion.div
        className="absolute left-0 right-0 top-0 h-px bg-gradient-to-r from-transparent via-primary/50 to-transparent"
        style={{ willChange: "transform" }}
        animate={{ y: ["0vh", "100vh"] }}
        transition={{ duration: 8, repeat: Infinity, ease: "linear" }}
      />

      {/* Morphing gradient orbs — will-change keeps each blurred layer composited,
          so the transform animation doesn't re-rasterize the heavy blur every frame */}
      <motion.div
        className="absolute left-1/4 top-1/4 h-[500px] w-[500px] rounded-full bg-primary/20 blur-[150px]"
        style={{ willChange: "transform" }}
        animate={{
          scale: [1, 1.2, 1],
          x: [0, 50, 0],
          y: [0, -30, 0],
        }}
        transition={{ duration: 10, repeat: Infinity, ease: "easeInOut" }}
      />
      <motion.div
        className="absolute right-1/4 bottom-1/4 h-[400px] w-[400px] rounded-full bg-accent/20 blur-[120px]"
        style={{ willChange: "transform" }}
        animate={{
          scale: [1.2, 1, 1.2],
          x: [0, -40, 0],
          y: [0, 40, 0],
        }}
        transition={{ duration: 12, repeat: Infinity, ease: "easeInOut" }}
      />
      <motion.div
        className="absolute right-1/3 top-1/2 h-[300px] w-[300px] rounded-full bg-chart-3/15 blur-[100px]"
        style={{ willChange: "transform" }}
        animate={{
          scale: [1, 1.3, 1],
          rotate: [0, 180, 360],
        }}
        transition={{ duration: 15, repeat: Infinity, ease: "linear" }}
      />
    </div>
  );
}

// Floating Particles Component
function FloatingParticles() {
  const [particles, setParticles] = useState<any[]>([]);

  useEffect(() => {
    setParticles(
      Array.from({ length: 20 }, (_, i) => ({
        id: i,
        size: Math.random() * 4 + 2,
        left: `${Math.random() * 100}%`,
        delay: Math.random() * 5,
        duration: Math.random() * 10 + 15,
      }))
    );
  }, []);

  if (particles.length === 0) return null;

  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden">
      {particles.map((particle) => (
        <motion.div
          key={particle.id}
          className="absolute rounded-full bg-primary/30"
          style={{
            width: particle.size,
            height: particle.size,
            left: particle.left,
            bottom: "-10%",
            willChange: "transform, opacity",
          }}
          animate={{
            y: [0, -1200],
            opacity: [0, 1, 1, 0],
            scale: [0.5, 1, 1, 0.5],
          }}
          transition={{
            duration: particle.duration,
            repeat: Infinity,
            delay: particle.delay,
            ease: "linear",
          }}
        />
      ))}
    </div>
  );
}

// Typing Text Animation Component
function TypewriterText({ text, className }: { text: string; className?: string }) {
  return (
    <motion.span className={className}>
      {text.split("").map((char, index) => (
        <motion.span
          key={index}
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{
            duration: 0.05,
            delay: index * 0.03,
            ease: "easeOut",
          }}
        >
          {char}
        </motion.span>
      ))}
    </motion.span>
  );
}

// Live Candlestick Chart Component
function LiveCandlestickChart() {
  const candles = [
    { open: 70, close: 60, high: 75, low: 55, bullish: false },
    { open: 60, close: 72, high: 78, low: 58, bullish: true },
    { open: 72, close: 65, high: 80, low: 62, bullish: false },
    { open: 65, close: 85, high: 88, low: 63, bullish: true },
    { open: 85, close: 78, high: 90, low: 75, bullish: false },
    { open: 78, close: 92, high: 95, low: 76, bullish: true },
    { open: 92, close: 88, high: 98, low: 85, bullish: false },
    { open: 88, close: 105, high: 108, low: 86, bullish: true },
    { open: 105, close: 95, high: 110, low: 92, bullish: false },
    { open: 95, close: 115, high: 118, low: 93, bullish: true },
  ];

  return (
    <div className="relative h-full w-full">
      <svg viewBox="0 0 400 150" className="h-full w-full" preserveAspectRatio="none">
        <defs>
          <linearGradient id="volumeGradient" x1="0%" y1="0%" x2="0%" y2="100%">
            <stop offset="0%" stopColor="rgb(16, 185, 129)" stopOpacity="0.3" />
            <stop offset="100%" stopColor="rgb(16, 185, 129)" stopOpacity="0" />
          </linearGradient>
        </defs>
        
        {/* Grid lines */}
        {[30, 60, 90, 120].map((y) => (
          <line key={y} x1="0" y1={y} x2="400" y2={y} stroke="currentColor" strokeOpacity={0.08} strokeWidth="1" />
        ))}
        
        {/* Candlesticks */}
        {candles.map((candle, i) => {
          const x = 20 + i * 38;
          const candleWidth = 20;
          const scale = 1.2;
          const bodyTop = Math.min(candle.open, candle.close) / scale;
          const bodyBottom = Math.max(candle.open, candle.close) / scale;
          const bodyHeight = bodyBottom - bodyTop;
          
          return (
            <motion.g key={i}>
              {/* Wick */}
              <motion.line
                x1={x + candleWidth / 2}
                y1={150 - candle.high / scale}
                x2={x + candleWidth / 2}
                y2={150 - candle.low / scale}
                stroke={candle.bullish ? "rgb(16, 185, 129)" : "rgb(239, 68, 68)"}
                strokeWidth="2"
                initial={{ pathLength: 0, opacity: 0 }}
                animate={{ pathLength: 1, opacity: 1 }}
                transition={{ duration: 0.5, delay: i * 0.1 }}
              />
              {/* Body */}
              <motion.rect
                x={x}
                y={150 - bodyBottom}
                width={candleWidth}
                height={Math.max(bodyHeight, 2)}
                fill={candle.bullish ? "rgb(16, 185, 129)" : "rgb(239, 68, 68)"}
                rx="2"
                initial={{ scaleY: 0, opacity: 0 }}
                animate={{ scaleY: 1, opacity: 1 }}
                transition={{ duration: 0.4, delay: i * 0.1 + 0.2 }}
                style={{ transformOrigin: "bottom" }}
              />
            </motion.g>
          );
        })}
        
        {/* Price line overlay */}
        <motion.path
          d="M20,75 Q60,85 100,65 T180,45 T260,55 T340,25 T400,20"
          fill="none"
          stroke="rgba(16, 185, 129, 0.5)"
          strokeWidth="2"
          strokeDasharray="5,5"
          initial={{ pathLength: 0 }}
          animate={{ pathLength: 1 }}
          transition={{ duration: 2, delay: 1 }}
        />
      </svg>
      
      {/* Pulsing current price indicator */}
      <motion.div
        className="absolute right-2 top-4 flex items-center gap-2"
        initial={{ opacity: 0, x: 20 }}
        animate={{ opacity: 1, x: 0 }}
        transition={{ delay: 1.5 }}
      >
        <motion.div
          className="h-2 w-2 rounded-full bg-primary"
          animate={{ scale: [1, 1.5, 1], opacity: [1, 0.5, 1] }}
          transition={{ duration: 1.5, repeat: Infinity }}
        />
        <span className="text-xs font-medium text-primary">$487.21</span>
      </motion.div>
    </div>
  );
}

// Animated Stats Counter
function AnimatedCounter({ value, suffix = "" }: { value: number; suffix?: string }) {
  return (
    <motion.span
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.5 }}
    >
      <motion.span
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ duration: 1 }}
      >
        {value}
      </motion.span>
      {suffix}
    </motion.span>
  );
}

// Hero Section Component with Premium Animations
function HeroSection() {
  const stockData = [
    { symbol: "RELIANCE", price: "2,950.20", change: "+1.2%", positive: true },
    { symbol: "TCS", price: "4,150.75", change: "+0.8%", positive: true },
    { symbol: "HDFCBANK", price: "1,530.40", change: "-0.5%", positive: false },
    { symbol: "INFY", price: "1,680.10", change: "+2.1%", positive: true },
    { symbol: "ICICIBANK", price: "1,080.35", change: "+1.5%", positive: true },
    { symbol: "SBIN", price: "760.80", change: "+0.4%", positive: true },
    { symbol: "BHARTIARTL", price: "1,120.50", change: "+3.2%", positive: true },
    { symbol: "ITC", price: "430.25", change: "-0.2%", positive: false },
  ];

  return (
    <section className="relative min-h-screen overflow-hidden pt-24 pb-16">
      {/* Animated Background Elements */}
      <AnimatedGridBackground />
      <FloatingParticles />

      <div className="relative mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="grid items-center gap-12 lg:grid-cols-2 lg:gap-16">
          {/* Hero Content */}
          <motion.div
            variants={staggerContainer}
            initial="initial"
            animate="animate"
            className="text-center lg:text-left min-w-0 w-full"
          >
            {/* Animated Badge */}
            <motion.div
              initial={{ opacity: 0, scale: 0.8, y: 20 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              transition={{ duration: 0.5, ease: "easeOut" }}
              className="mb-6 inline-flex items-center gap-2 rounded-full border border-primary/30 bg-primary/10 px-4 py-2 text-sm text-primary"
            >
              <motion.div
                animate={{ rotate: 360 }}
                transition={{ duration: 3, repeat: Infinity, ease: "linear" }}
              >
                <Zap className="h-4 w-4" />
              </motion.div>
              <span>Powered by Advanced ML Models</span>
              <motion.span
                className="ml-1 inline-block h-2 w-2 rounded-full bg-primary"
                animate={{ opacity: [1, 0.3, 1] }}
                transition={{ duration: 1.5, repeat: Infinity }}
              />
            </motion.div>

            {/* Animated Headline */}
            <motion.h1
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.3 }}
              className="text-3xl font-bold leading-tight tracking-tight text-foreground sm:text-5xl lg:text-6xl xl:text-7xl text-balance"
            >
              <motion.span
                initial={{ opacity: 0, y: 30 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.6, delay: 0.2 }}
                className="block"
              >
                The Future of
              </motion.span>
              <motion.span
                initial={{ opacity: 0, y: 30 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.6, delay: 0.4 }}
                className="block"
              >
                <span className="relative">
                  <span className="text-glow-emerald text-primary">AI-Driven</span>
                  <motion.span
                    className="absolute -inset-1 -z-10 rounded-lg bg-primary/20 blur-xl"
                    animate={{ opacity: [0.5, 0.8, 0.5] }}
                    transition={{ duration: 2, repeat: Infinity }}
                  />
                </span>
              </motion.span>
              <motion.span
                initial={{ opacity: 0, y: 30 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.6, delay: 0.6 }}
                className="block"
              >
                Market Intelligence
              </motion.span>
            </motion.h1>

            {/* Animated Description */}
            <motion.p
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.6, delay: 0.8 }}
              className="mt-6 max-w-xl text-lg leading-relaxed text-muted-foreground lg:max-w-none lg:text-xl text-pretty"
            >
              Deep fundamental research for Indian equities — intrinsic-value
              models, screening, filings analysis, and the reasoning behind every
              number. Anything you want, everything you need.
            </motion.p>

            {/* Animated CTA Buttons */}
            <motion.div
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.6, delay: 1 }}
              className="mt-10 flex flex-col justify-center gap-4 sm:flex-row lg:justify-start"
            >
              <motion.div whileHover={{ scale: 1.02 }} whileTap={{ scale: 0.98 }}>
                <Link href="/dashboard">
                  <Button
                    size="lg"
                    className="glow-emerald group relative overflow-hidden bg-primary text-primary-foreground hover:bg-primary/90"
                  >
                    <motion.span
                      className="absolute inset-0 bg-gradient-to-r from-transparent via-white/20 to-transparent"
                      animate={{ x: ["-200%", "200%"] }}
                      transition={{ duration: 2, repeat: Infinity, repeatDelay: 3 }}
                    />
                    Get Early Access
                    <ArrowRight className="ml-2 h-4 w-4 transition-transform group-hover:translate-x-1" />
                  </Button>
                </Link>
              </motion.div>
              <motion.div whileHover={{ scale: 1.02 }} whileTap={{ scale: 0.98 }}>
                <Button
                  size="lg"
                  variant="outline"
                  className="group border-border/50 bg-secondary/50 hover:bg-secondary"
                >
                  <motion.div
                    animate={{ scale: [1, 1.2, 1] }}
                    transition={{ duration: 2, repeat: Infinity }}
                  >
                    <Play className="mr-2 h-4 w-4" />
                  </motion.div>
                  View Live Demo
                </Button>
              </motion.div>
            </motion.div>

            {/* App store badges — coming soon (placeholders, not yet clickable) */}
            <motion.div
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.6, delay: 1.1 }}
              className="mt-8 flex flex-col items-center gap-3 lg:items-start"
            >
              <span className="text-[11px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                Coming soon on mobile
              </span>
              <div className="flex flex-wrap items-center justify-center gap-3 lg:justify-start">
                {[
                  {
                    top: "Download on the",
                    main: "App Store",
                    svg: (
                      <svg viewBox="0 0 384 512" className="h-6 w-6" fill="currentColor" aria-hidden="true">
                        <path d="M318.7 268.7c-.2-36.7 16.4-64.4 50-84.8-18.8-26.9-47.2-41.7-84.7-44.6-35.5-2.8-74.3 20.7-88.5 20.7-15 0-49.4-19.7-76.4-19.7C63.3 141.2 4 184.8 4 273.5q0 39.3 14.4 81.2c12.8 36.7 59 126.7 107.2 125.2 25.2-.6 43-17.9 75.8-17.9 31.8 0 48.3 17.9 76.4 17.9 48.6-.7 90.4-82.5 102.6-119.3-65.2-30.7-61.7-90-61.7-91.9zm-56.6-164.2c27.3-32.4 24.8-61.9 24-72.5-24.1 1.4-52 16.4-67.9 34.9-17.5 19.8-27.8 44.3-25.6 71.9 26.1 2 49.9-11.4 69.5-34.3z" />
                      </svg>
                    ),
                  },
                  {
                    top: "Get it on",
                    main: "Google Play",
                    svg: (
                      <svg viewBox="0 0 512 512" className="h-6 w-6" fill="currentColor" aria-hidden="true">
                        <path d="M325.3 234.3 104.6 13l280.8 161.2-60.1 60.1zM47 0C34 6.8 25.3 19.2 25.3 35.3v441.3c0 16.1 8.7 28.5 21.7 35.3l256.6-256L47 0zm425.2 225.6-58.9-34.1-65.7 64.5 65.7 64.5 60.1-34.1c18-14.3 18-46.5-1.2-60.8zM104.6 499l220.7-221.3 60.1 60.1L104.6 499z" />
                      </svg>
                    ),
                  },
                ].map((b) => (
                  <div
                    key={b.main}
                    aria-disabled="true"
                    title="Coming soon"
                    className="relative inline-flex cursor-default select-none items-center gap-3 rounded-xl border border-border/60 bg-secondary/40 px-4 py-2.5 opacity-80"
                  >
                    <span className="text-foreground">{b.svg}</span>
                    <span className="flex flex-col leading-tight">
                      <span className="text-[10px] text-muted-foreground">{b.top}</span>
                      <span className="text-sm font-semibold text-foreground">{b.main}</span>
                    </span>
                    <span className="ml-1 rounded-full border border-primary/40 bg-primary/10 px-2 py-0.5 text-[9px] font-bold uppercase tracking-wider text-primary">
                      Soon
                    </span>
                  </div>
                ))}
              </div>
            </motion.div>

            {/* Trust badges */}
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.6, delay: 1.2 }}
              className="mt-10 flex flex-col sm:flex-row flex-wrap items-center justify-center gap-4 sm:gap-6 lg:justify-start"
            >
              <div className="flex items-center gap-2 text-sm text-muted-foreground">
                <ShieldCheck className="h-4 w-4 text-primary" />
                <span>Bank-grade Security</span>
              </div>
              <div className="flex items-center gap-2 text-sm text-muted-foreground">
                <Zap className="h-4 w-4 text-primary" />
                <span>Real-time Data</span>
              </div>
              <div className="flex items-center gap-2 text-sm text-muted-foreground">
                <Brain className="h-4 w-4 text-primary" />
                <span>AI-Powered</span>
              </div>
            </motion.div>
          </motion.div>

          {/* Hero Visual - Premium Animated Dashboard */}
          <motion.div
            initial={{ opacity: 0, y: 50, rotateX: 10 }}
            animate={{ opacity: 1, y: 0, rotateX: 0 }}
            transition={{ duration: 1, delay: 0.5, ease: "easeOut" }}
            className="relative perspective-1000 min-w-0 w-full"
          >
            <div className="relative mx-auto w-full max-w-lg lg:max-w-none">
              {/* Glow behind dashboard */}
              <motion.div
                className="absolute -inset-2 sm:-inset-4 rounded-3xl bg-gradient-to-r from-primary/30 via-accent/20 to-chart-3/30 blur-xl sm:blur-2xl"
                animate={{ opacity: [0.5, 0.8, 0.5] }}
                transition={{ duration: 4, repeat: Infinity }}
              />

              {/* Main Dashboard Card */}
              <motion.div
                className="glass glow-purple relative rounded-3xl p-4 sm:p-6 overflow-hidden w-full"
                whileHover={{ scale: 1.01 }}
                transition={{ duration: 0.3 }}
              >
                {/* Animated border gradient */}
                <motion.div
                  className="absolute inset-0 rounded-3xl opacity-50"
                  style={{
                    background: "linear-gradient(90deg, transparent, rgba(16, 185, 129, 0.3), transparent)",
                    backgroundSize: "200% 100%",
                  }}
                  animate={{ backgroundPosition: ["200% 0", "-200% 0"] }}
                  transition={{ duration: 3, repeat: Infinity, ease: "linear" }}
                />

                {/* Header */}
                <div className="relative mb-6 flex flex-col items-start gap-3 sm:flex-row sm:items-center sm:justify-between sm:gap-0">
                  <div>
                    <motion.p
                      className="text-sm text-muted-foreground"
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      transition={{ delay: 1 }}
                    >
                      Portfolio Value
                    </motion.p>
                    <motion.div
                      className="flex items-baseline gap-2"
                      initial={{ opacity: 0, x: -20 }}
                      animate={{ opacity: 1, x: 0 }}
                      transition={{ delay: 1.2 }}
                    >
                      <span className="text-2xl sm:text-3xl font-bold text-foreground">₹24,84,293</span>
                    </motion.div>
                  </div>
                  <motion.div
                    className="flex items-center gap-2 rounded-full bg-primary/20 px-4 py-2 text-sm font-medium text-primary"
                    initial={{ opacity: 0, scale: 0.8 }}
                    animate={{ opacity: 1, scale: 1 }}
                    transition={{ delay: 1.4 }}
                  >
                    <motion.div
                      animate={{ y: [0, -2, 0] }}
                      transition={{ duration: 1, repeat: Infinity }}
                    >
                      <TrendingUp className="h-4 w-4" />
                    </motion.div>
                    +12.4% today
                  </motion.div>
                </div>

                {/* Live Stock Ticker */}
                <div className="mb-4 overflow-hidden rounded-xl bg-secondary/30 py-2 sm:py-3 w-full">
                  <motion.div
                    animate={{ x: [0, -1200] }}
                    transition={{ duration: 25, repeat: Infinity, ease: "linear" }}
                    className="flex gap-8 whitespace-nowrap"
                  >
                    {[...stockData, ...stockData].map((stock, i) => (
                      <motion.div
                        key={i}
                        className="flex items-center gap-3 rounded-lg bg-secondary/30 px-3 py-1"
                        whileHover={{ scale: 1.05, backgroundColor: "rgba(255,255,255,0.1)" }}
                      >
                        <span className="font-semibold text-foreground">{stock.symbol}</span>
                        <span className="text-muted-foreground">₹{stock.price}</span>
                        <span className={stock.positive ? "text-primary font-medium" : "text-destructive font-medium"}>
                          {stock.change}
                        </span>
                      </motion.div>
                    ))}
                  </motion.div>
                </div>

                {/* Candlestick Chart */}
                <motion.div
                  className="mb-6 h-48 rounded-xl bg-secondary/30 p-4 relative overflow-hidden"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ delay: 0.8 }}
                >
                  <LiveCandlestickChart />
                </motion.div>

                {/* Stats Grid with animations */}
                <div className="grid grid-cols-3 gap-2 sm:gap-4">
                  {[
                    { label: "Active Positions", value: 24, icon: BarChart3, suffix: "" },
                    { label: "Win Rate", value: 87, icon: TrendingUp, suffix: "%" },
                    { label: "Avg Return", value: 18.2, icon: LineChart, suffix: "%" },
                  ].map((stat, index) => (
                    <motion.div
                      key={stat.label}
                      className="group rounded-xl bg-secondary/30 p-2 sm:p-4 text-center transition-all hover:bg-secondary/50"
                      initial={{ opacity: 0, y: 20 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ delay: 1.5 + index * 0.1 }}
                      whileHover={{ scale: 1.02 }}
                    >
                      <stat.icon className="mx-auto mb-2 h-5 w-5 text-primary transition-transform group-hover:scale-110" />
                      <p className="text-lg sm:text-2xl font-bold text-foreground">
                        <AnimatedCounter value={stat.value} suffix={stat.suffix} />
                      </p>
                      <p className="text-[10px] sm:text-xs text-muted-foreground">{stat.label}</p>
                    </motion.div>
                  ))}
                </div>
              </motion.div>

              {/* Floating notification cards */}
              <motion.div
                initial={{ opacity: 0, x: 50, y: -20 }}
                animate={{ opacity: 1, x: 0, y: 0 }}
                transition={{ delay: 1.8, duration: 0.5 }}
                className="absolute -right-2 top-0 sm:-right-12 sm:top-6 md:-right-16 md:top-8 z-20 scale-90 sm:scale-100 origin-top-right"
              >
                <motion.div
                  animate={{ y: [0, -8, 0], rotate: [0, 1, 0] }}
                  transition={{ duration: 4, repeat: Infinity, ease: "easeInOut" }}
                  className="glass rounded-2xl p-4 shadow-2xl"
                >
                  <div className="flex items-center gap-3">
                    <motion.div
                      className="rounded-full bg-primary/20 p-2"
                      animate={{ scale: [1, 1.1, 1] }}
                      transition={{ duration: 2, repeat: Infinity }}
                    >
                      <Brain className="h-5 w-5 text-primary" />
                    </motion.div>
                    <div>
                      <p className="text-sm font-semibold text-foreground">AI Signal</p>
                      <p className="text-xs text-primary">Strong Buy - RELIANCE</p>
                    </div>
                  </div>
                </motion.div>
              </motion.div>

              <motion.div
                initial={{ opacity: 0, x: -50, y: 20 }}
                animate={{ opacity: 1, x: 0, y: 0 }}
                transition={{ delay: 2, duration: 0.5 }}
                className="absolute -left-2 bottom-16 sm:-left-12 sm:bottom-24 md:-left-16 md:bottom-28 z-20 scale-90 sm:scale-100 origin-bottom-left"
              >
                <motion.div
                  animate={{ y: [0, 8, 0], rotate: [0, -1, 0] }}
                  transition={{ duration: 5, repeat: Infinity, ease: "easeInOut", delay: 1 }}
                  className="glass rounded-2xl p-4 shadow-2xl"
                >
                  <div className="flex items-center gap-3">
                    <motion.div
                      className="rounded-full bg-accent/20 p-2"
                      animate={{ rotate: [0, 10, -10, 0] }}
                      transition={{ duration: 3, repeat: Infinity }}
                    >
                      <Bell className="h-5 w-5 text-accent" />
                    </motion.div>
                    <div>
                      <p className="text-sm font-semibold text-foreground">Alert</p>
                      <p className="text-xs text-muted-foreground">TCS hit target price</p>
                    </div>
                  </div>
                </motion.div>
              </motion.div>

              <motion.div
                initial={{ opacity: 0, y: 30 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 2.2, duration: 0.5 }}
                className="absolute -bottom-6 sm:-bottom-10 md:-bottom-12 left-1/2 -translate-x-1/2 z-20 scale-90 sm:scale-100 origin-bottom"
              >
                <motion.div
                  animate={{ y: [0, -5, 0] }}
                  transition={{ duration: 3, repeat: Infinity, ease: "easeInOut", delay: 0.5 }}
                  className="glass rounded-2xl px-6 py-3 shadow-2xl"
                >
                  <div className="flex items-center gap-4">
                    <div className="flex -space-x-2">
                      {[0, 1, 2].map((i) => (
                        <motion.div
                          key={i}
                          className="h-8 w-8 rounded-full border-2 border-background bg-gradient-to-br from-primary to-accent"
                          initial={{ scale: 0 }}
                          animate={{ scale: 1 }}
                          transition={{ delay: 2.4 + i * 0.1 }}
                        />
                      ))}
                    </div>
                    <div>
                      <p className="text-sm font-semibold text-foreground">10,000+</p>
                      <p className="text-xs text-muted-foreground">Active Traders</p>
                    </div>
                  </div>
                </motion.div>
              </motion.div>
            </div>
          </motion.div>
        </div>
      </div>
    </section>
  );
}

// Problem Section - Show the Pain
function ProblemSection() {
  const painPoints = [
    {
      icon: FileText,
      title: "Reading Reports",
      description: "Hours spent parsing through complex financial documents and SEC filings",
    },
    {
      icon: Search,
      title: "Tracking News",
      description: "Constantly monitoring multiple sources for market-moving information",
    },
    {
      icon: BarChart3,
      title: "Comparing Companies",
      description: "Manual analysis across dozens of metrics and industry benchmarks",
    },
  ];

  return (
    <section className="relative py-24 overflow-hidden">
      <div className="pointer-events-none absolute inset-0">
        <div className="absolute left-0 top-1/2 h-96 w-96 -translate-y-1/2 rounded-full bg-destructive/10 blur-[150px]" />
      </div>

      <div className="relative mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6 }}
          className="mb-16 text-center"
        >
          <span className="mb-4 inline-block rounded-full bg-destructive/10 px-4 py-2 text-sm font-medium text-destructive">
            The Problem
          </span>
          <h2 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl lg:text-5xl text-balance">
            Retail Investors Spend Hours<br />Making Decisions with Incomplete Data
          </h2>
          <p className="mx-auto mt-6 max-w-2xl text-lg text-muted-foreground">
            The traditional approach to investment research is broken. Most investors still rely on fragmented information and gut feelings.
          </p>
        </motion.div>

        <div className="grid gap-6 md:grid-cols-3">
          {painPoints.map((point, index) => (
            <motion.div
              key={point.title}
              initial={{ opacity: 0, y: 30 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.5, delay: index * 0.1 }}
              className="glass rounded-2xl p-8 text-center group hover:border-destructive/30 transition-colors"
            >
              <div className="mx-auto mb-6 flex h-16 w-16 items-center justify-center rounded-2xl bg-destructive/10">
                <XCircle className="h-8 w-8 text-destructive" />
              </div>
              <point.icon className="mx-auto mb-4 h-8 w-8 text-muted-foreground" />
              <h3 className="mb-2 text-xl font-semibold text-foreground">
                {point.title}
              </h3>
              <p className="text-muted-foreground">{point.description}</p>
              <div className="mt-4 text-sm font-medium text-destructive">
                Time wasted: 3-5 hours/day
              </div>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  );
}

// Solution Section - Visual Workflow
export function SolutionSection() {
  const steps = [
    {
      icon: Upload,
      title: "Upload a Company",
      description: "Simply enter a ticker or company name",
    },
    {
      icon: Brain,
      title: "AI Analyzes Filings",
      description: "Our AI processes SEC filings, earnings calls & reports",
    },
    {
      icon: Globe,
      title: "News + Financials",
      description: "Real-time news sentiment merged with financial data",
    },
    {
      icon: Target,
      title: "Investment Recommendation",
      description: "Get actionable insights with confidence scores",
    },
  ];

  return (
    <section id="how-it-works" className="relative py-24 overflow-hidden">
      <div className="pointer-events-none absolute inset-0">
        <div className="absolute right-0 top-1/2 h-96 w-96 -translate-y-1/2 rounded-full bg-primary/15 blur-[150px]" />
      </div>

      <div className="relative mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6 }}
          className="mb-16 text-center"
        >
          <span className="mb-4 inline-block rounded-full bg-primary/10 px-4 py-2 text-sm font-medium text-primary">
            The Solution
          </span>
          <h2 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl lg:text-5xl text-balance">
            From Upload to Insight in Seconds
          </h2>
          <p className="mx-auto mt-6 max-w-2xl text-lg text-muted-foreground">
            Our AI-powered platform transforms complex financial analysis into simple, actionable recommendations.
          </p>
        </motion.div>

        {/* Workflow Steps */}
        <div className="relative">
          {/* Connection Line */}
          <div className="absolute left-1/2 top-0 hidden h-full w-px -translate-x-1/2 bg-gradient-to-b from-primary/50 via-primary/30 to-primary/50 lg:block" />

          <div className="grid gap-8 lg:gap-12">
            {steps.map((step, index) => (
              <motion.div
                key={step.title}
                initial={{ opacity: 0, x: index % 2 === 0 ? -50 : 50 }}
                whileInView={{ opacity: 1, x: 0 }}
                viewport={{ once: true }}
                transition={{ duration: 0.6, delay: index * 0.15 }}
                className={`flex items-center gap-8 ${
                  index % 2 === 0 ? "lg:flex-row" : "lg:flex-row-reverse"
                }`}
              >
                <div className={`flex-1 ${index % 2 === 0 ? "lg:text-right" : "lg:text-left"}`}>
                  <div className={`glass inline-block rounded-2xl p-6 ${index % 2 === 0 ? "lg:ml-auto" : "lg:mr-auto"}`}>
                    <h3 className="mb-2 text-xl font-semibold text-foreground">
                      {step.title}
                    </h3>
                    <p className="text-muted-foreground">{step.description}</p>
                  </div>
                </div>

                {/* Center Icon */}
                <div className="relative z-10 hidden lg:block">
                  <motion.div
                    whileHover={{ scale: 1.1 }}
                    className="flex h-16 w-16 items-center justify-center rounded-2xl bg-primary glow-emerald"
                  >
                    <step.icon className="h-8 w-8 text-primary-foreground" />
                  </motion.div>
                  <div className="absolute -bottom-2 left-1/2 -translate-x-1/2 text-sm font-medium text-primary">
                    {index + 1}
                  </div>
                </div>

                {/* Mobile Icon */}
                <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-primary lg:hidden">
                  <step.icon className="h-6 w-6 text-primary-foreground" />
                </div>

                <div className="hidden flex-1 lg:block" />
              </motion.div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}

// Features Section - 6 Cards
export function FeaturesSection() {
  const features = [
    {
      icon: Brain,
      title: "AI Analysis",
      description: "Deep learning models analyze thousands of data points to provide actionable insights.",
      colorClass: "bg-primary/10 text-primary",
    },
    {
      icon: TrendingUp,
      title: "Market Data",
      description: "Real-time market data from global exchanges with sub-second updates.",
      colorClass: "bg-accent/10 text-accent",
    },
    {
      icon: ShieldCheck,
      title: "Risk Scoring",
      description: "Proprietary risk assessment algorithms to protect your portfolio.",
      colorClass: "bg-chart-3/10 text-chart-3",
    },
    {
      icon: Mic,
      title: "Voice Assistant",
      description: "Ask questions and get instant answers about any stock or market trend.",
      colorClass: "bg-primary/10 text-primary",
    },
    {
      icon: Wallet,
      title: "Portfolio Tracking",
      description: "Unified dashboard to monitor all your investments across brokers.",
      colorClass: "bg-accent/10 text-accent",
    },
    {
      icon: Bell,
      title: "Real-Time Alerts",
      description: "Customizable notifications for price movements, news, and earnings updates.",
      colorClass: "bg-chart-3/10 text-chart-3",
    },
  ];

  return (
    <section id="features" className="relative py-24">
      <div className="pointer-events-none absolute inset-0">
        <div className="absolute left-0 top-1/2 h-96 w-96 -translate-y-1/2 rounded-full bg-primary/10 blur-[150px]" />
        <div className="absolute right-0 top-1/3 h-80 w-80 rounded-full bg-accent/10 blur-[120px]" />
      </div>

      <div className="relative mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6 }}
          className="mb-16 text-center"
        >
          <span className="mb-4 inline-block rounded-full bg-primary/10 px-4 py-2 text-sm font-medium text-primary">
            Features
          </span>
          <h2 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl text-balance">
            Everything You Need in One Platform
          </h2>
          <p className="mx-auto mt-4 max-w-2xl text-muted-foreground text-pretty">
            Powerful tools designed to give you an edge in the market.
          </p>
        </motion.div>

        {/* 6 Feature Cards Grid */}
        <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {features.map((feature, index) => {
            const Icon = feature.icon;

            return (
              <motion.div
                key={feature.title}
                initial={{ opacity: 0, y: 30 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true }}
                transition={{ duration: 0.5, delay: index * 0.1 }}
                whileHover={{ scale: 1.02, transition: { duration: 0.2 } }}
                className="glass group relative cursor-pointer overflow-hidden rounded-2xl p-6 transition-all"
              >
                <div className="absolute -right-10 -top-10 h-40 w-40 rounded-full bg-primary/5 blur-3xl transition-all group-hover:bg-primary/10" />

                <div className="relative">
                  <div className={`mb-4 inline-flex rounded-xl p-3 ${feature.colorClass.split(" ")[0]}`}>
                    <Icon className={`h-6 w-6 ${feature.colorClass.split(" ")[1]}`} />
                  </div>
                  <h3 className="mb-2 text-xl font-semibold text-foreground">
                    {feature.title}
                  </h3>
                  <p className="text-muted-foreground text-pretty">{feature.description}</p>
                </div>
              </motion.div>
            );
          })}
        </div>
      </div>
    </section>
  );
}

// Comparison Section
function ComparisonSection() {
  const comparisons = [
    { traditional: "Hours of research", platform: "30 seconds" },
    { traditional: "Multiple tools & tabs", platform: "One unified platform" },
    { traditional: "Manual analysis", platform: "AI-powered insights" },
    { traditional: "Scattered news sources", platform: "Aggregated & analyzed" },
    { traditional: "Delayed information", platform: "Real-time data" },
    { traditional: "Subjective decisions", platform: "Data-driven recommendations" },
  ];

  return (
    <section className="relative py-24 overflow-hidden">
      <div className="pointer-events-none absolute inset-0">
        <div className="absolute left-1/2 top-1/2 h-96 w-96 -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary/10 blur-[150px]" />
      </div>

      <div className="relative mx-auto max-w-5xl px-4 sm:px-6 lg:px-8">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6 }}
          className="mb-16 text-center"
        >
          <span className="mb-4 inline-block rounded-full bg-primary/10 px-4 py-2 text-sm font-medium text-primary">
            Why ERA AI?
          </span>
          <h2 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl text-balance">
            Traditional Research vs ERA AI
          </h2>
        </motion.div>

        <motion.div
          initial={{ opacity: 0, y: 30 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6 }}
          className="glass rounded-3xl overflow-hidden"
        >
          {/* Header */}
          <div className="grid grid-cols-2 bg-secondary/30">
            <div className="p-4 sm:p-6 text-center border-r border-border/30">
              <h3 className="text-sm sm:text-lg font-semibold text-muted-foreground">Traditional Research</h3>
            </div>
            <div className="p-4 sm:p-6 text-center bg-primary/10">
              <h3 className="text-sm sm:text-lg font-semibold text-primary">ERA AI</h3>
            </div>
          </div>

          {/* Comparison Rows */}
          {comparisons.map((row, index) => (
            <motion.div
              key={index}
              initial={{ opacity: 0, x: -20 }}
              whileInView={{ opacity: 1, x: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.4, delay: index * 0.1 }}
              className="grid grid-cols-2 border-t border-border/30"
            >
              <div className="flex items-center justify-center gap-2 sm:gap-3 p-3 sm:p-5 border-r border-border/30 text-center sm:text-left text-xs sm:text-base">
                <XCircle className="hidden sm:block h-5 w-5 shrink-0 text-destructive/70" />
                <span className="text-muted-foreground">{row.traditional}</span>
              </div>
              <div className="flex items-center justify-center gap-2 sm:gap-3 p-3 sm:p-5 bg-primary/5 text-center sm:text-left text-xs sm:text-base">
                <CheckCircle2 className="hidden sm:block h-5 w-5 shrink-0 text-primary" />
                <span className="font-medium text-foreground">{row.platform}</span>
              </div>
            </motion.div>
          ))}
        </motion.div>
      </div>
    </section>
  );
}

// Stats Section
function StatsSection() {
  const stats = [
    { value: "5,000+", label: "Stocks Tracked" },
    { value: "20M+", label: "Daily Price Records" },
    { value: "10 Years", label: "Fundamentals History" },
    { value: "Since 1996", label: "Price History Depth" },
  ];

  return (
    <section className="relative py-24">
      <div className="pointer-events-none absolute inset-0">
        <div className="absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-primary/50 to-transparent" />
        <div className="absolute inset-x-0 bottom-0 h-px bg-gradient-to-r from-transparent via-primary/50 to-transparent" />
      </div>

      <div className="relative mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <motion.div
          initial={{ opacity: 0 }}
          whileInView={{ opacity: 1 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6 }}
          className="glass rounded-3xl p-8 sm:p-12"
        >
          <div className="grid gap-8 sm:grid-cols-2 lg:grid-cols-4">
            {stats.map((stat, index) => (
              <motion.div
                key={stat.label}
                initial={{ opacity: 0, y: 20 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true }}
                transition={{ duration: 0.5, delay: index * 0.1 }}
                className="text-center"
              >
                <p className="text-glow-emerald text-4xl font-bold text-primary sm:text-5xl">
                  {stat.value}
                </p>
                <p className="mt-2 text-muted-foreground">{stat.label}</p>
              </motion.div>
            ))}
          </div>
        </motion.div>
      </div>
    </section>
  );
}

// FAQ Section
export function FAQSection() {
  const [openIndex, setOpenIndex] = useState<number | null>(0);

  const faqs = [
    {
      question: "What exactly is ERA?",
      answer: "ERA (Equity Research Assistant) is a local-first AI platform for Indian stock market investors. It delivers institutional-grade analysis — DCF valuations, sector screening, portfolio intelligence, macro overlays, and a personalised AI chat — all running directly on your machine with data from over 5,000 NSE &amp; BSE listed companies.",
    },
    {
      question: "Is my data safe? Does ERA send anything to the cloud?",
      answer: "ERA is local-first. Your portfolio, watchlist, and financial data never leave your computer. ERA uses secure AI inference for analysis and fetches market data from authoritative financial data providers — but no personally identifiable information is ever stored on our servers. Your investment data stays yours.",
    },
    {
      question: "How much does ERA cost?",
      answer: "ERA is currently in private beta and free for early access members. Pricing will be announced before the public launch. Early waitlist members will receive preferential rates and extended trial access.",
    },
    {
      question: "Do I need to be a professional investor to use ERA?",
      answer: "No. ERA is designed for any investor who takes their money seriously — from experienced fund managers to retail investors building their first equity portfolio. The AI explains analysis in plain English and adapts to your level of sophistication.",
    },
    {
      question: "Which stocks and markets does ERA cover?",
      answer: "ERA covers 5,000+ NSE &amp; BSE listed companies with deep price history, financial data from FY2015 onwards, and macro data series including Nifty, VIX, Repo Rate, CPI, USD/INR, and Brent Crude.",
    },
    {
      question: "When will ERA be publicly available?",
      answer: "Currently in a closed private beta. Public launch is planned for later in 2026. Waitlist members get early access and will be the first to know.",
    },
  ];

  return (
    <section id="faq" className="relative py-24">
      <div className="pointer-events-none absolute inset-0">
        <div className="absolute right-0 top-1/2 h-80 w-80 -translate-y-1/2 rounded-full bg-accent/10 blur-[120px]" />
      </div>

      <div className="relative mx-auto max-w-3xl px-4 sm:px-6 lg:px-8">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6 }}
          className="mb-16 text-center"
        >
          <span className="mb-4 inline-block rounded-full bg-primary/10 px-4 py-2 text-sm font-medium text-primary">
            FAQ
          </span>
          <h2 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl text-balance">
            Frequently Asked Questions
          </h2>
          <p className="mx-auto mt-4 max-w-xl text-muted-foreground">
            Got questions? We have answers.
          </p>
        </motion.div>

        <div className="space-y-4">
          {faqs.map((faq, index) => (
            <motion.div
              key={index}
              initial={{ opacity: 0, y: 20 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.4, delay: index * 0.05 }}
              className="glass rounded-2xl overflow-hidden"
            >
              <button
                onClick={() => setOpenIndex(openIndex === index ? null : index)}
                className="flex w-full items-center justify-between p-6 text-left"
              >
                <span className="text-lg font-medium text-foreground">{faq.question}</span>
                <ChevronDown
                  className={`h-5 w-5 shrink-0 text-muted-foreground transition-transform ${
                    openIndex === index ? "rotate-180" : ""
                  }`}
                />
              </button>
              <motion.div
                initial={false}
                animate={{
                  height: openIndex === index ? "auto" : 0,
                  opacity: openIndex === index ? 1 : 0,
                }}
                transition={{ duration: 0.3 }}
                className="overflow-hidden"
              >
                <div className="px-6 pb-6 text-muted-foreground">{faq.answer}</div>
              </motion.div>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  );
}

// Final CTA Section
function FinalCTASection() {
  return (
    <section className="relative py-24">
      <div className="pointer-events-none absolute inset-0">
        <div className="absolute left-1/2 top-1/2 h-[500px] w-[500px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary/20 blur-[180px]" />
      </div>

      <div className="relative mx-auto max-w-4xl px-4 text-center sm:px-6 lg:px-8">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6 }}
          className="glass glow-emerald rounded-3xl p-12 sm:p-16"
        >
          <Sparkles className="mx-auto mb-6 h-12 w-12 text-primary" />
          <h2 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl lg:text-5xl text-balance">
            Ready to Make Smarter Investment Decisions?
          </h2>
          <p className="mx-auto mt-6 max-w-2xl text-lg text-muted-foreground text-pretty">
            Join thousands of investors who have transformed their research process. Start your free trial today - no credit card required.
          </p>
          <div className="mt-10 flex flex-col justify-center gap-4 sm:flex-row">
            <Button
              size="lg"
              className="glow-emerald bg-primary text-primary-foreground hover:bg-primary/90 text-lg px-8 py-6"
            >
              Start Free Today
              <ArrowRight className="ml-2 h-5 w-5" />
            </Button>
          </div>
          <p className="mt-6 text-sm text-muted-foreground">
            14-day free trial. Cancel anytime.
          </p>
        </motion.div>
      </div>
    </section>
  );
}

// Footer Component
export function Footer() {
  const [subEmail, setSubEmail] = useState("");
  const [subState, setSubState] = useState<"idle" | "loading" | "success" | "error">("idle");

  async function handleSubscribe() {
    if (!subEmail || !subEmail.includes("@")) return;
    setSubState("loading");
    try {
      const res = await fetch("/api/subscribe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: subEmail }),
      });
      setSubState(res.ok ? "success" : "error");
    } catch {
      setSubState("error");
    }
  }

  return (
    <footer className="relative border-t border-border/50 py-16">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="grid gap-12 lg:grid-cols-4">
          {/* Brand */}
          <div className="lg:col-span-1">
            <Link href="/" className="flex items-center gap-2 hover:opacity-80 transition-opacity">
              <div className="relative flex h-9 w-9 items-center justify-center rounded-lg bg-primary/20">
                <Activity className="h-5 w-5 text-primary" />
              </div>
              <span className="text-xl font-bold text-foreground">
                ERA AI
              </span>
            </Link>
            <p className="mt-4 max-w-xs text-sm text-muted-foreground">
              Indian Equity Research Assistant. Built for serious investors.
            </p>
          </div>

          {/* Links */}
          <div className="grid grid-cols-2 gap-8 sm:grid-cols-3 lg:col-span-2">
            {[
              {
                title: "Product",
                links: [
                  { label: "About ERA", href: "/about" },
                  { label: "Pricing", href: "/pricing" },
                  { label: "FAQs", href: "/faq" },
                  { label: "Press", href: "/press" },
                ],
              },
              {
                title: "Legal",
                links: [
                  { label: "Privacy Policy", href: "/privacy" },
                  { label: "Terms of Service", href: "/terms" },
                ],
              },
              {
                title: "Support",
                links: [
                  { label: "Contact Us", href: "/contact" },
                  { label: "How it Works", href: "/how-it-works" },
                ],
              },
            ].map((section) => (
              <div key={section.title}>
                <h3 className="mb-4 text-sm font-semibold text-foreground">
                  {section.title}
                </h3>
                <ul className="space-y-3">
                  {section.links.map((link) => (
                    <li key={link.label}>
                      <a
                        href={link.href}
                        className="text-sm text-muted-foreground transition-colors hover:text-foreground"
                      >
                        {link.label}
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>

          {/* Newsletter */}
          <div className="lg:col-span-1">
            <h3 className="mb-4 text-sm font-semibold text-foreground">
              Stay Updated
            </h3>
            <p className="mb-4 text-sm text-muted-foreground">
              Get the latest news and updates delivered to your inbox.
            </p>
            {subState === "success" ? (
              <p className="text-sm text-green-500 font-medium">Thanks! Check your inbox.</p>
            ) : (
              <form onSubmit={handleSubscribe} className="flex flex-col gap-2">
                <div className="flex gap-2">
                  <input
                    type="email"
                    value={subEmail}
                    onChange={(e) => setSubEmail(e.target.value)}
                    disabled={subState === "loading"}
                    placeholder="Enter your email"
                    className="flex-1 rounded-lg border border-border bg-secondary/50 px-4 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-50"
                    required
                  />
                  <Button
                    type="submit"
                    disabled={subState === "loading"}
                    className="bg-primary text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                  >
                    {subState === "loading" ? "..." : "Subscribe"}
                  </Button>
                </div>
                {subState === "error" && (
                  <p className="text-xs text-red-500">Something went wrong. Please try again.</p>
                )}
              </form>
            )}
          </div>
        </div>

        {/* Bottom */}
        <div className="mt-12 flex flex-col items-center justify-between gap-4 border-t border-border/50 pt-8 sm:flex-row">
          <p className="text-sm text-muted-foreground">
            © 2025–2026 ERA (Equity Research Analytics). All rights reserved.<br />
            For informational purposes only. Not investment advice.
          </p>
          <div className="flex gap-6">
            <a href="https://www.instagram.com/fintervue/" className="text-sm text-muted-foreground transition-colors hover:text-foreground">Instagram</a>
            <a href="https://in.linkedin.com/company/fintervue" className="text-sm text-muted-foreground transition-colors hover:text-foreground">LinkedIn</a>
            <a href="https://www.youtube.com/@Fintervue" className="text-sm text-muted-foreground transition-colors hover:text-foreground">YouTube</a>
          </div>
        </div>

        {/* Made in India */}
        <div className="mt-8 flex items-center justify-center gap-2 text-sm text-muted-foreground">
          <svg width="22" height="15" viewBox="0 0 36 24" aria-hidden="true" style={{ borderRadius: 2, overflow: "hidden", boxShadow: "0 0 0 1px rgba(0,0,0,0.08)" }}>
            <rect width="36" height="8" y="0" fill="#FF9933" />
            <rect width="36" height="8" y="8" fill="#FFFFFF" />
            <rect width="36" height="8" y="16" fill="#138808" />
            <circle cx="18" cy="12" r="3" fill="none" stroke="#000080" strokeWidth="0.8" />
          </svg>
          <span>Built with <span className="text-primary">&hearts;</span> for India</span>
        </div>
      </div>
    </footer>
  );
}

// Main Page Component
export default function LandingPage() {
  return (
    <main className="min-h-screen bg-background overflow-x-hidden">
      <Navigation />
      <HeroSection />
      <ProblemSection />
      <SolutionSection />
      <FeaturesSection />
      <ComparisonSection />
      <StatsSection />
      <FAQSection />
      <FinalCTASection />
      <Footer />
    </main>
  );
}
