#!/bin/bash
# Weekly analyst-guidance refresh from yfinance → in_guidance.duckdb.
#
# Guidance lives in its OWN DuckDB (in_guidance.duckdb), separate from the
# copy-swap analytics DB, so this does NOT go through trigger_job/copy_swap.
# It runs in_guidance.py --build directly (the build writes fine while the API is
# live), then bounces this env's API so it reopens the file and serves the fresh
# estimates, and posts a Slack summary.
#
# Scheduled from the EC2 crontab — Saturday evening. Role is derived from the
# checkout dir by cron_lib.sh (…era-dev… → dev, else prod).
source "$(dirname "$0")/cron_lib.sh"

LOG="$REPO/cron_guidance.log"
echo "$(date '+%Y-%m-%d %H:%M:%S UTC')  guidance refresh start (role=$ERA_ROLE)" | tee -a "$LOG"

"$PY" "$REPO/in_guidance.py" --build >> "$LOG" 2>&1
RC=$?

# Reopen in_guidance.duckdb in the API so users see the fresh estimates.
PM2_BIN="$(command -v pm2 || true)"
if [ -n "$PM2_BIN" ]; then
  "$PM2_BIN" restart "era-api-$ERA_ROLE" >> "$LOG" 2>&1
else
  echo "WARN: pm2 not on PATH — skipped API restart; run 'pm2 restart era-api-$ERA_ROLE' manually" | tee -a "$LOG"
fi

STATS=$("$PY" "$REPO/in_guidance.py" --status 2>/dev/null | grep -E "Analyst estimates|Price targets" | sed 's/^ *//' | tr '\n' ' | ')
ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
notify "$ICON ERA weekly guidance refresh done (rc=$RC, env=$ERA_ROLE). $STATS"
echo "$(date '+%Y-%m-%d %H:%M:%S UTC')  guidance refresh done (rc=$RC)" | tee -a "$LOG"
