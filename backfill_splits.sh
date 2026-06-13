#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  One-shot historical splits/bonuses back-fill.
#  Runs `india_market.py --splits` (Layer 1 yfinance history + Layer 2 NSE/BSE
#  bonus/split labels). Stops the API for the DuckDB write lock (~30 min), then
#  restarts and removes its own cron entry (so it runs exactly once).
#  Scheduled off-hours. After this, the DQ price_outlier check suppresses moves
#  that coincide with a recorded split/bonus.
#  Runs from the ~/era-dev checkout (which has --splits; main doesn't until promoted).
# ─────────────────────────────────────────────────────────────────
REPO=/home/ubuntu/era-dev
DB=/home/ubuntu/india_market.duckdb
PY="$REPO/venv/bin/python3"
LOG="$REPO/backfill_splits.log"
PM2_APPS="era-api-dev era-api-prod"

echo "" >> "$LOG"; echo "$(date '+%F %T')  splits back-fill starting" >> "$LOG"
cd "$REPO" || exit 1

pm2 stop $PM2_APPS >> "$LOG" 2>&1
if command -v fuser >/dev/null 2>&1; then
  for _i in $(seq 1 15); do fuser "$DB" >/dev/null 2>&1 || break; sleep 2; done
else
  sleep 8
fi

"$PY" india_market.py --splits >> "$LOG" 2>&1
RC=$?

pm2 restart $PM2_APPS >> "$LOG" 2>&1
echo "$(date '+%F %T')  splits back-fill done (rc=$RC)" >> "$LOG"

# ── Slack summary (always) ──
SB=$("$PY" - <<'PYEOF'
import duckdb
try:
    c = duckdb.connect("/home/ubuntu/india_market.duckdb", read_only=True)
    n = c.execute("SELECT COUNT(*) FROM corporate_actions WHERE action_type IN ('split','bonus')").fetchone()[0]
    sym = c.execute("SELECT COUNT(DISTINCT symbol) FROM corporate_actions WHERE action_type IN ('split','bonus')").fetchone()[0]
    c.close(); print(f"{n}|{sym}")
except Exception:
    print("?|?")
PYEOF
)
ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
bash "$REPO/notify_slack.sh" "$ICON ERA splits/bonuses back-fill done (rc=$RC). ${SB%%|*} split/bonus rows across ${SB##*|} symbols."

# One-shot: remove this job from crontab so it doesn't repeat.
crontab -l 2>/dev/null | grep -v 'backfill_splits.sh' | crontab - 2>/dev/null || true
