#!/bin/bash
# Monthly financials refresh — via COPY-SWAP (no API downtime). Writes a scratch
# copy of the analytics DB, runs the non-destructive reconcile against it, then
# atomically swaps it in and reopens the API. Env-aware (resolves from script dir).
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$REPO_DIR/venv/bin/python3"
LOG_FILE="/home/ubuntu/era-logs/financials_refresh.log"
# Per-env live DB + API port by role (NOT the deploy-reset checkout symlink).
if [[ "$REPO_DIR" == *era-dev* ]]; then
    REAL_DB="${ERA_LIVE_DB:-/home/ubuntu/india_market_dev.duckdb}"; PORT=5051
else
    REAL_DB="${ERA_LIVE_DB:-/home/ubuntu/india_market.duckdb}"; PORT=5050
fi
export ERA_REOPEN_URLS="http://127.0.0.1:$PORT/internal/db/reopen"
export ERA_INTERNAL_TOKEN="$(grep -E '^ERA_INTERNAL_TOKEN=' "$REPO_DIR/.env" 2>/dev/null | head -1 | cut -d= -f2-)"
export PY="$PYTHON" REPO="$REPO_DIR"

echo "" >> "$LOG_FILE"
echo "$(date '+%Y-%m-%d %H:%M:%S UTC')  financials refresh starting (copy-swap; live=$REAL_DB)" >> "$LOG_FILE"
[ -x "$PYTHON" ]  || { echo "ERROR: python missing at $PYTHON" >> "$LOG_FILE"; exit 1; }
[ -f "$REAL_DB" ] || { echo "ERROR: db missing at $REAL_DB" >> "$LOG_FILE"; exit 1; }
cd "$REPO_DIR" || exit 1

"$PYTHON" "$REPO_DIR/swap_writer.py" --live "$REAL_DB" --log "$LOG_FILE" --ok-codes 0 -- \
    bash -c '"$PY" "$REPO/cron_refresh_financials.py"'
RC=$?
echo "$(date '+%Y-%m-%d %H:%M:%S UTC')  financials refresh done (rc=$RC)" >> "$LOG_FILE"

# ── Slack summary (always) ──
CURFY=$(REAL_DB="$REAL_DB" "$PYTHON" - <<'PYEOF'
import duckdb, datetime, os
try:
    t = datetime.date.today(); fy = t.year if t.month >= 4 else t.year - 1
    c = duckdb.connect(os.environ["REAL_DB"], read_only=True)
    cur = c.execute("SELECT COUNT(DISTINCT symbol) FROM financials WHERE quarter=0 AND year>=?", [fy]).fetchone()[0]
    c.close(); print(f"{cur}|FY{fy}")
except Exception:
    print("?|?")
PYEOF
)
ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
bash "$REPO_DIR/notify_slack.sh" "$ICON ERA monthly financials refresh done (rc=$RC, copy-swap). ${CURFY%%|*} companies now at ${CURFY##*|}+."
