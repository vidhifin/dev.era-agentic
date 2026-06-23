#!/usr/bin/env bash
# Safe deploy for the PROD environment (main branch → era-agentic checkout).
#
# Usage:
#   ./deploy-prod.sh                 full deploy (frontend build + backend restart)
#   ./deploy-prod.sh --backend-only  skip the frontend build (env/Python-only changes) — fast, no node_modules risk
#   ./deploy-prod.sh --frontend-only build + restart web only (no API/worker restart)
#   ./deploy-prod.sh --clean         force a clean node_modules reinstall
#
# Why this exists: building while the web process holds open file handles inside
# node_modules corrupts the tree ("Cannot find module next/dist/bin/next"). This
# script stops the web process first, uses an isolated npm cache, and verifies the
# next binary before building.
set -euo pipefail

ENVNAME="prod"
CHECKOUT="/home/ubuntu/era-agentic"
BRANCH="main"
WEB="era-web-prod"; API="era-api-prod"; WORKER="era-data-worker-prod"

MODE="full"; CLEAN=0
for a in "$@"; do
  case "$a" in
    --backend-only)  MODE="backend"  ;;
    --frontend-only) MODE="frontend" ;;
    --clean)         CLEAN=1 ;;
    *) echo "unknown arg: $a"; exit 1 ;;
  esac
done

echo "▶ Deploy $ENVNAME  (branch=$BRANCH, mode=$MODE, clean=$CLEAN)"

# 1) disk-space guard — npm install needs ~1GB; a full disk causes partial extracts
USE=$(df -P "$CHECKOUT" 2>/dev/null | awk 'NR==2{gsub("%","",$5); print $5}')
echo "  disk: ${USE}% used"
if [ "${USE:-0}" -ge 92 ]; then
  echo "  ✖ Disk ${USE}% full — free space first (npm install needs headroom)."; exit 1
fi

# 2) sync code — server is deploy-only, so hard-reset to the remote (drops stray local edits)
cd "$CHECKOUT"
rm -f .git/index.lock 2>/dev/null || true
git fetch origin "$BRANCH"
git reset --hard "origin/$BRANCH"
echo "  now at: $(git log -1 --format='%h %s')"

# 3) frontend build (unless backend-only)
if [ "$MODE" != "backend" ]; then
  cd "$CHECKOUT/frontend"
  echo "▶ Frontend build — stopping $WEB first (prevents node_modules corruption)…"
  pm2 stop "$WEB" || true
  CACHE="/tmp/npm-$ENVNAME-cache"
  # Deep integrity check — bin AND an internal dir Turbopack requires (a partial
  # extract leaves bin/next present but inner dirs missing → Turbopack panic).
  next_ok() {
    [ -x node_modules/next/dist/bin/next ] && \
    [ -d node_modules/next/dist/server/route-modules/pages/vendored/contexts ]
  }
  if [ "$CLEAN" -eq 1 ] || ! next_ok; then
    echo "  clean install (corrupt/missing next or --clean)…"
    rm -rf node_modules .next
    npm install --no-audit --no-fund --cache "$CACHE"
  else
    npm install --no-audit --no-fund
  fi
  if ! next_ok; then
    echo "  ✖ next still incomplete — wiping caches and retrying clean…"
    rm -rf node_modules .next ~/.npm/_cacache; rm -rf node_modules   # double-rm: npm rmdir race
    npm install --no-audit --no-fund --cache "/tmp/npm-$ENVNAME-fresh-$$"
  fi
  next_ok || { echo "  ✖ next package still corrupt after reinstall — aborting."; exit 1; }
  echo "  next OK — building…"
  rm -rf .next
  if ! npm run build; then
    echo "  ✖ build failed — one full clean-reinstall retry…"
    rm -rf node_modules .next ~/.npm/_cacache; rm -rf node_modules   # double-rm: npm rmdir race
    npm install --no-audit --no-fund --cache "/tmp/npm-$ENVNAME-retry-$$"
    npm run build
  fi
  pm2 restart "$WEB"
fi

# 4) backend restart (unless frontend-only)
if [ "$MODE" != "frontend" ]; then
  echo "▶ Restarting backend: $API $WORKER"
  pm2 restart "$API" "$WORKER"
fi

echo "✅ $ENVNAME deploy complete."
pm2 ls
