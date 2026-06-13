#!/bin/bash
# Monthly financials refresh. Stops the API procs to release the DuckDB write
# lock, runs the refresh, restarts them. DB_PATH is a symlink on the new server
# (era-agentic/india_market.duckdb -> /home/ubuntu/india_market.duckdb).
REPO_DIR="/home/ubuntu/era-agentic"
DB_PATH="$REPO_DIR/india_market.duckdb"
PYTHON="$REPO_DIR/venv/bin/python3"
LOG_FILE="/home/ubuntu/era-logs/financials_refresh.log"
PM2_APPS="era-api-dev era-api-prod"

echo "" >> "$LOG_FILE"
echo "$(date '+%Y-%m-%d %H:%M:%S UTC')  financials refresh starting" >> "$LOG_FILE"
[ -x "$PYTHON" ]  || { echo "ERROR: python missing at $PYTHON" >> "$LOG_FILE"; exit 1; }
[ -f "$DB_PATH" ] || { echo "ERROR: db missing at $DB_PATH" >> "$LOG_FILE"; exit 1; }

cd "$REPO_DIR" || exit 1
echo "$(date '+%H:%M:%S')  stopping API ($PM2_APPS)…" >> "$LOG_FILE"
pm2 stop $PM2_APPS >> "$LOG_FILE" 2>&1
# wait for the DuckDB write lock to actually release
if command -v fuser >/dev/null 2>&1; then
    for _i in $(seq 1 15); do fuser "$DB_PATH" >/dev/null 2>&1 || break; sleep 2; done
else
    sleep 10
fi

"$PYTHON" cron_refresh_financials.py >> "$LOG_FILE" 2>&1
RC=$?

echo "$(date '+%H:%M:%S')  restarting API (rc=$RC)…" >> "$LOG_FILE"
pm2 restart $PM2_APPS >> "$LOG_FILE" 2>&1
echo "$(date '+%Y-%m-%d %H:%M:%S UTC')  financials refresh done (rc=$RC)" >> "$LOG_FILE"

# ── Slack summary (always) ──
CURFY=$("$PYTHON" - <<'PYEOF'
import duckdb, datetime
try:
    t = datetime.date.today(); fy = t.year if t.month >= 4 else t.year - 1
    c = duckdb.connect("/home/ubuntu/era-agentic/india_market.duckdb", read_only=True)
    cur = c.execute("SELECT COUNT(DISTINCT symbol) FROM financials WHERE quarter=0 AND year>=?", [fy]).fetchone()[0]
    c.close(); print(f"{cur}|FY{fy}")
except Exception:
    print("?|?")
PYEOF
)
ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
bash "$REPO_DIR/notify_slack.sh" "$ICON ERA monthly financials refresh done (rc=$RC). ${CURFY%%|*} companies now at ${CURFY##*|}+."
