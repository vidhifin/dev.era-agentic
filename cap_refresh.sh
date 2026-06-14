#!/bin/bash
# Semi-annual AMFI Large/Mid/Small cap refresh — via COPY-SWAP (no API downtime),
# then S3 upload of the swapped-in file. Env-aware (resolves from script dir).
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$REPO/venv/bin/python3"
LOG=/home/ubuntu/era-logs/cap_refresh.log
# Per-env live DB + API port by role (NOT the deploy-reset checkout symlink).
if [[ "$REPO" == *era-dev* ]]; then
    REAL_DB="${ERA_LIVE_DB:-/home/ubuntu/india_market_dev.duckdb}"; PORT=5051
else
    REAL_DB="${ERA_LIVE_DB:-/home/ubuntu/india_market.duckdb}"; PORT=5050
fi
export ERA_REOPEN_URLS="http://127.0.0.1:$PORT/internal/db/reopen"
export ERA_INTERNAL_TOKEN="$(grep -E '^ERA_INTERNAL_TOKEN=' "$REPO/.env" 2>/dev/null | head -1 | cut -d= -f2-)"
export PY REPO

cd "$REPO" || exit 1
echo "$(date -u '+%F %T')  cap refresh START (copy-swap; live=$REAL_DB)" >> "$LOG"
"$PY" "$REPO/swap_writer.py" --live "$REAL_DB" --log "$LOG" --ok-codes 0 -- \
    bash -c '"$PY" "$REPO/cap_refresh.py"'
RC=$?
[ $RC -eq 0 ] && command -v aws >/dev/null 2>&1 && aws s3 cp "$REAL_DB" s3://era-market-db/india_market.duckdb >> "$LOG" 2>&1
echo "$(date -u '+%F %T')  cap refresh DONE rc=$RC" >> "$LOG"

# ── Slack summary (always) ──
CAPS=$(REAL_DB="$REAL_DB" "$PY" - <<'PYEOF'
import duckdb, os
try:
    c = duckdb.connect(os.environ["REAL_DB"], read_only=True)
    rows = c.execute("SELECT cap_category, COUNT(*) FROM companies WHERE cap_category IS NOT NULL GROUP BY cap_category ORDER BY 1").fetchall()
    c.close(); print(", ".join(f"{k}:{v}" for k, v in rows) or "none")
except Exception:
    print("?")
PYEOF
)
ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
bash "$REPO/notify_slack.sh" "$ICON ERA semi-annual cap refresh done (rc=$RC, copy-swap). Cap categories — $CAPS."
