#!/bin/bash
# ERA — git sync script
# Run: bash git_sync.sh

set -e
cd "$(dirname "$0")"

echo ""
echo "═══════════════════════════════════════════"
echo "  ERA — GitHub Sync"
echo "═══════════════════════════════════════════"
echo ""

# ── 1. Check for open PRs ─────────────────────────────────────────────────────
echo "▶ Checking for open pull requests..."
PR_JSON=$(curl -s --max-time 8 \
  -H "Accept: application/vnd.github.v3+json" \
  "https://api.github.com/repos/Mukul-Pandit/era-agentic/pulls?state=open&per_page=10" 2>/dev/null || echo "[]")

# Detect API errors (rate limit, auth issue) vs real PR list
python3 - <<'PYEOF'
import sys, json, os

raw = open("/dev/stdin").read() if False else None

import subprocess
result = subprocess.run(
    ["curl", "-s", "--max-time", "8",
     "-H", "Accept: application/vnd.github.v3+json",
     "https://api.github.com/repos/Mukul-Pandit/era-agentic/pulls?state=open&per_page=10"],
    capture_output=True, text=True
)
raw = result.stdout.strip()

try:
    data = json.loads(raw)
except Exception:
    print("  ⚠  Could not parse GitHub response — check PRs manually at:")
    print("  https://github.com/Mukul-Pandit/era-agentic/pulls")
    sys.exit(0)

# GitHub API error response is a dict, not a list
if isinstance(data, dict):
    msg = data.get("message", "Unknown error")
    print(f"  ⚠  GitHub API: {msg}")
    print("  Check PRs manually at: https://github.com/Mukul-Pandit/era-agentic/pulls")
    sys.exit(0)

# Real PR list
if not data:
    print("  No open pull requests. ✓")
else:
    print(f"  Found {len(data)} open PR(s):")
    for pr in data:
        print(f"  ● PR #{pr['number']}: {pr['title']}")
        print(f"    {pr['head']['ref']} → {pr['base']['ref']}")
        print(f"    {pr['html_url']}")
    print()
    print("  Review/merge PRs on GitHub before continuing.")
PYEOF

echo ""
read -p "  Press Enter to pull latest and commit, or Ctrl+C to abort: "

# ── 2. Pull latest from remote ────────────────────────────────────────────────
echo ""
echo "▶ Pulling latest from origin/main..."
git fetch origin
git pull --rebase origin main
echo "  Up to date. ✓"

# ── 3. Stage all changes ──────────────────────────────────────────────────────
echo ""
echo "▶ Staging changes..."
git add \
  build_macro_data.py \
  era-server/alerts/config.yaml \
  era-server/alerts/morning_brief.py \
  era-server/chat_route.py \
  era-server/main.py \
  era-server/google_auth_route.py \
  era_chat.html \
  login.html \
  landing.html \
  stock_analyzer.html \
  user_context.py

echo ""
git status --short
echo ""

# ── 4. Commit ─────────────────────────────────────────────────────────────────
echo "▶ Committing..."
git commit -m "feat: landing page, Google Sign-In, hyper-personalised chat, India VIX

Landing page & auth:
- New landing.html: animated canvas background, ticker strip, stats, features
- Google Sign-In via GIS in landing hero (set GOOGLE_CLIENT_ID in .env)
- google_auth_route.py: JWT decode, session cookies, /auth/google/* routes
- login.html: consistent ERA logo, clean role-selector (no passwords)
- Consistent ERA SVG logo (navy + gold rising chart) across all 4 pages

Chat improvements:
- Rewrote ERA system prompt: plain-English explanations of every number,
  conversational probing for thesis/horizon/buy price, no inline disclaimer
- SEBI disclaimer moved to permanent bar above chat input (shown once only)
- Probe question dedup: won't re-ask same question within 6 turns
- user_context.py: per-user context scoped by user_id (Google email or default)
  with automatic DB migration for user_id column
- chat_route.py: reads era_user_email cookie, threads user_id to context

Morning brief:
- Zerodha portfolio radar section with live price/P&L per holding
- Fallback to top-searched tickers when portfolio not connected
- morning_brief.py: get_radar_snapshot(), _build_radar_html()

Macro & data:
- India VIX added to build_macro_data.py YFINANCE_SERIES
- India VIX chip button in stock_analyzer.html macro explorer tab"

# ── 5. Push ───────────────────────────────────────────────────────────────────
echo ""
echo "▶ Pushing to origin/main..."
git push origin main

echo ""
echo "═══════════════════════════════════════════"
echo "  ✓ All changes pushed to GitHub!"
echo "═══════════════════════════════════════════"
echo ""
