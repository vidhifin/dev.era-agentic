#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  ERA — Weekly universe refresh (NSE + BSE company lists)  Cron: 0 3 * * 0
#  Picks up NEW listings. Via COPY-SWAP (no API downtime): writes a scratch copy,
#  runs NSE (--companies) + BSE (load_bse_companies) against it, swaps it in.
#  Env-aware (resolves checkout + live DB from the script location).
# ─────────────────────────────────────────────────────────────────
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$REPO_DIR/venv/bin/python3"
LOG_FILE="$REPO_DIR/refresh_universe.log"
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
echo "════════════════════════════════════════" >> "$LOG_FILE"
echo "$(date '+%Y-%m-%d %H:%M:%S')  Universe refresh starting (copy-swap; live=$REAL_DB)" >> "$LOG_FILE"
[ -x "$PYTHON" ] || { echo "ERROR: python not found at $PYTHON" >> "$LOG_FILE"; exit 1; }
[ -f "$REAL_DB" ] || { echo "ERROR: db missing at $REAL_DB" >> "$LOG_FILE"; exit 1; }
cd "$REPO_DIR" || exit 1

# NSE must succeed (gates the swap); BSE is best-effort (|| true) so a BSE-feed
# blip doesn't discard the NSE update. Both write the scratch ($LOCAL_DB_PATH).
"$PYTHON" "$REPO_DIR/swap_writer.py" --live "$REAL_DB" --log "$LOG_FILE" --ok-codes 0 -- \
    bash -c '"$PY" "$REPO/india_market.py" --companies && { "$PY" "$REPO/load_bse_companies.py" --db "$LOCAL_DB_PATH" || true; }'
RC=$?
echo "$(date '+%Y-%m-%d %H:%M:%S')  Universe refresh done (rc=$RC)" >> "$LOG_FILE"

# ── Slack summary (always) ──
UNIV=$(REAL_DB="$REAL_DB" "$PYTHON" - <<'PYEOF'
import duckdb, os
try:
    c = duckdb.connect(os.environ["REAL_DB"], read_only=True)
    tot = c.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    nse = c.execute("SELECT COUNT(*) FROM companies WHERE exchange IS NULL OR exchange='NSE'").fetchone()[0]
    bse = c.execute("SELECT COUNT(*) FROM companies WHERE exchange='BSE'").fetchone()[0]
    c.close(); print(f"{tot}|{nse}|{bse}")
except Exception:
    print("?|?|?")
PYEOF
)
IFS='|' read -r U_TOT U_NSE U_BSE <<< "$UNIV"
ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
bash "$REPO_DIR/notify_slack.sh" "$ICON ERA weekly universe refresh done (rc=$RC, copy-swap). ${U_TOT} companies (${U_NSE} NSE + ${U_BSE} BSE-only)."

echo "$(date '+%Y-%m-%d %H:%M:%S')  Universe refresh complete" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"
exit 0
