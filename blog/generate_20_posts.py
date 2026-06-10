#!/usr/bin/env python3
"""
generate_20_posts.py — Manually run to generate 20 blog posts in one go.

Gemini is used first; when the daily quota runs out it automatically
switches to Claude Haiku and continues without interruption.

Setup (once):
    pip install -r requirements.txt     # installs anthropic too
    # add ANTHROPIC_API_KEY to blog/.env  (fallback only)

Usage:
    cd era-agentic/blog
    python generate_20_posts.py
    python generate_20_posts.py --count 10   # generate fewer posts
"""
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import argparse
import time
from pathlib import Path

# Load env files BEFORE importing blog_agent (it reads GEMINI_API_KEY at import time)
from dotenv import load_dotenv
_BASE = Path(__file__).parent
load_dotenv(_BASE / ".env.local")          # production overrides (gitignored)
load_dotenv(_BASE / ".env")                # local dev keys
load_dotenv(_BASE.parent / ".env")         # repo-root fallback

from blog_agent import run_blog_pipeline, _call, SITE_NAME  # noqa: E402

# ── Curated topic pool (top-up if LLM returns fewer than COUNT) ──────────────
TOPIC_POOL = [
    "Top Nifty 50 stocks to buy in 2026 for long-term wealth",
    "How SEBI's new F&O regulations affect retail traders",
    "Understanding Nifty Bank constituents and their weightage",
    "Step-by-step guide to reading quarterly results like an analyst",
    "Small-cap vs large-cap investing: which wins in 2026",
    "Debt mutual funds vs Fixed Deposits: 2026 comparison",
    "How FII net buying predicts Sensex direction",
    "Options strategies for beginners: covered calls and puts",
    "Best sector mutual funds for 10-year wealth creation",
    "How to read an annual report: the 5 most important sections",
    "DCF valuation made simple: calculate intrinsic value in 10 minutes",
    "India GDP growth outlook 2026 and equity market implications",
    "RSI and MACD explained: practical technical analysis guide",
    "Dividend investing strategy for ₹1 lakh monthly passive income",
    "Mid-cap index funds: risk-reward breakdown for SIP investors",
    "How RBI repo rate changes ripple through equity markets",
    "Warren Buffett's 5 most applicable lessons for Indian investors",
    "Swing trading vs long-term investing: honest pros and cons",
    "SIP vs lump sum: the maths behind the debate",
    "Promoter pledging red flags: how to spot them before the crash",
    "India VIX decoded: how fear index shapes your portfolio",
    "Top-performing multicap mutual funds over 5 years",
    "Portfolio hedging with Nifty puts: a practical walkthrough",
    "Gold vs equities: 20-year historical returns in Indian rupees",
    "EV sector stocks India 2026: separating opportunity from hype",
]


def generate_topic_batch(n: int) -> list:
    """Ask the LLM for n distinct, trending finance topics in one call."""
    result = _call(
        f"You are a viral finance content strategist for '{SITE_NAME}'.",
        f"Generate exactly {n} DISTINCT, highly specific, high-traffic blog post topics "
        "for Indian retail stock market investors in 2026.\n"
        "Each topic must be punchy, specific, and SEO-optimised.\n"
        f"Output: exactly {n} topics, one per line. No numbers, no bullets, no quotes.",
        max_tokens=1024,
    )
    return [t.strip() for t in result.splitlines() if t.strip()][:n]


def main():
    parser = argparse.ArgumentParser(description="Generate multiple ERA blog posts in one run.")
    parser.add_argument("--count", type=int, default=20, help="Number of posts to generate (default: 20)")
    args = parser.parse_args()
    count = max(1, args.count)

    print()
    print("=" * 72)
    print(f"  ERA BLOG GENERATOR  —  {count} posts")
    print("=" * 72)

    # ── Step 1: Generate all topics upfront ──────────────────────────────────
    print(f"\n[Topics] Asking LLM for {count} trending topics…")
    topics = generate_topic_batch(count)

    # Top up from curated pool if LLM returned fewer
    if len(topics) < count:
        used = set(t.lower() for t in topics)
        extras = [t for t in TOPIC_POOL if t.lower() not in used]
        topics += extras[: count - len(topics)]

    topics = topics[:count]
    print(f"  → {len(topics)} topics ready\n")
    for i, t in enumerate(topics, 1):
        print(f"     {i:2d}. {t}")

    # ── Step 2: Run pipeline for each topic ──────────────────────────────────
    print()
    successes: list = []
    failures:  list = []

    for idx, topic in enumerate(topics, 1):
        print(f"\n{'─' * 72}")
        print(f"  [{idx:2d}/{count}]  {topic}")
        print("─" * 72)

        try:
            ok = run_blog_pipeline(topic)
            if ok:
                successes.append(topic)
                print(f"  ✓  Published  [{idx}/{count}]", flush=True)
            else:
                failures.append((idx, topic, "pipeline returned False (content too short?)"))
                print(f"  ✗  Skipped   [{idx}/{count}]", flush=True)
        except KeyboardInterrupt:
            print("\n[!] Interrupted by user. Saving progress…")
            failures.append((idx, topic, "interrupted"))
            break
        except Exception as exc:
            failures.append((idx, topic, str(exc)))
            print(f"  ✗  Error    [{idx}/{count}]: {exc}", flush=True)

        # Small pause between posts — be polite to APIs
        if idx < count:
            time.sleep(3)

    # ── Summary ──────────────────────────────────────────────────────────────
    print()
    print("=" * 72)
    print(f"  COMPLETE — {len(successes)}/{count} posts published successfully")

    if failures:
        print(f"\n  Failed ({len(failures)}):")
        for i, topic, reason in failures:
            print(f"    [{i:2d}] {topic[:55]!s:<55}  {reason[:50]}")

    print("=" * 72)
    print()

    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
