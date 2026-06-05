#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
#  serve_frontend.sh — build the Next.js app and (re)start it under PM2.
#
#  Single source of truth for serving the frontend, used by BOTH:
#    • CI deploy   — invoked over SSH by .github/workflows/deploy.yml
#    • local sim   — run it on your machine to rehearse the EC2 flow
#
#  It cd's to ../frontend relative to this script, so it runs from anywhere.
#
#  Environment (all optional):
#    PM2_WEB_APP    PM2 process name              (default: era-web)
#    PORT           port `next start` binds to     (default: 3000)
#    SKIP_INSTALL   set to 1 to skip `npm ci`      (faster local re-runs)
#    SKIP_BUILD     set to 1 to skip `next build`  (serve an existing .next)
#
#  NEXT_PUBLIC_* build-time vars are read by Next.js from frontend/.env.production
#  or frontend/.env.local. Set those on the box / locally BEFORE running this —
#  this script deliberately does not inject or hardcode any secrets.
# ─────────────────────────────────────────────────────────────────
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTEND_DIR="$(cd "$SCRIPT_DIR/../frontend" && pwd)"
PM2_WEB_APP="${PM2_WEB_APP:-era-web}"
export PORT="${PORT:-3000}"

cd "$FRONTEND_DIR"

echo "==> Frontend dir: $FRONTEND_DIR"
echo "==> Node $(node -v 2>/dev/null || echo '??') | npm $(npm -v 2>/dev/null || echo '??')"

if [ "${SKIP_INSTALL:-0}" != "1" ]; then
  echo "==> Installing dependencies (npm ci)"
  npm ci
else
  echo "==> SKIP_INSTALL=1 — skipping npm ci"
fi

if [ "${SKIP_BUILD:-0}" != "1" ]; then
  echo "==> Building production bundle (npm run build)"
  npm run build
else
  echo "==> SKIP_BUILD=1 — skipping next build"
fi

echo "==> (Re)starting PM2 app '$PM2_WEB_APP' on port $PORT"
if pm2 describe "$PM2_WEB_APP" > /dev/null 2>&1; then
  # --update-env re-reads PORT (and any newly-set vars) from the current shell
  pm2 reload "$PM2_WEB_APP" --update-env
else
  # `npm start` -> `next start`; next honours the PORT env var
  pm2 start npm --name "$PM2_WEB_APP" -- start
fi
pm2 save

echo "==> Waiting for http://localhost:$PORT to respond"
for i in $(seq 1 30); do
  if curl -sf -m 5 "http://localhost:$PORT/" > /dev/null 2>&1; then
    echo "    frontend ready after ${i}s"
    pm2 describe "$PM2_WEB_APP" | grep -E 'status|name' || true
    exit 0
  fi
  sleep 1
done

echo "    frontend did NOT respond on port $PORT after 30s — last 40 log lines:"
pm2 logs "$PM2_WEB_APP" --lines 40 --nostream || true
exit 1
