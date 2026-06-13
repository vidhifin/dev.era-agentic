#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  ERA — Weekly universe refresh (NSE + BSE company lists)
#  Cron (EC2):  0 3 * * 0   (Sun 03:00 IST-ish)
#
#  Picks up NEW listings on both exchanges. Nothing else refreshes the
#  `companies` table on a schedule — the daily server_update.sh only fills
#  PRICES for symbols already present. New listings then get prices on the
#  next daily run and financials on the next monthly run.
#
#  Writes to india_market.duckdb, so the API (DuckDB lock) is stopped first,
#  same pattern as server_update.sh / cron_refresh_financials.sh.
# ─────────────────────────────────────────────────────────────────
REPO_DIR="/home/ubuntu/era-agentic"
DB_PATH="$REPO_DIR/india_market.duckdb"
PYTHON="$REPO_DIR/venv/bin/python3"
LOG_FILE="$REPO_DIR/refresh_universe.log"
PM2_APPS="era-api-dev era-api-prod"

echo "" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"
echo "$(date '+%Y-%m-%d %H:%M:%S')  Universe refresh starting" >> "$LOG_FILE"

cd "$REPO_DIR" || exit 1
[ -x "$PYTHON" ] || { echo "ERROR: python not found at $PYTHON" >> "$LOG_FILE"; exit 1; }

# Release the DuckDB write lock.
echo "$(date '+%Y-%m-%d %H:%M:%S')  Stopping API…" >> "$LOG_FILE"
pm2 stop $PM2_APPS >> "$LOG_FILE" 2>&1
if command -v fuser >/dev/null 2>&1; then
    for _i in $(seq 1 15); do fuser "$DB_PATH" >/dev/null 2>&1 || break; sleep 2; done
else
    sleep 10
fi

echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/2] NSE company list…" >> "$LOG_FILE"
"$PYTHON" india_market.py --companies >> "$LOG_FILE" 2>&1 \
  && echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/2] NSE OK" >> "$LOG_FILE" \
  || echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/2] NSE FAILED — continuing" >> "$LOG_FILE"

echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/2] BSE company list…" >> "$LOG_FILE"
"$PYTHON" load_bse_companies.py --db "$DB_PATH" >> "$LOG_FILE" 2>&1 \
  && echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/2] BSE OK" >> "$LOG_FILE" \
  || echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/2] BSE FAILED — continuing" >> "$LOG_FILE"

# Restart the API.
echo "$(date '+%Y-%m-%d %H:%M:%S')  Restarting API…" >> "$LOG_FILE"
pm2 restart $PM2_APPS >> "$LOG_FILE" 2>&1

# ── Slack summary (always) ──
UNIV=$("$PYTHON" - <<'PYEOF'
import duckdb
try:
    c = duckdb.connect("/home/ubuntu/era-agentic/india_market.duckdb", read_only=True)
    tot = c.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    nse = c.execute("SELECT COUNT(*) FROM companies WHERE exchange IS NULL OR exchange='NSE'").fetchone()[0]
    bse = c.execute("SELECT COUNT(*) FROM companies WHERE exchange='BSE'").fetchone()[0]
    c.close(); print(f"{tot}|{nse}|{bse}")
except Exception:
    print("?|?|?")
PYEOF
)
IFS='|' read -r U_TOT U_NSE U_BSE <<< "$UNIV"
bash "$REPO_DIR/notify_slack.sh" "✅ ERA weekly universe refresh done. ${U_TOT} companies (${U_NSE} NSE + ${U_BSE} BSE-only)."

echo "$(date '+%Y-%m-%d %H:%M:%S')  Universe refresh complete" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"
exit 0
