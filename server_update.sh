#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  ERA — Server daily price update  (Cron: 30 11 * * 1-5, 5 PM IST)
#
#  Pipeline:
#    1. Fill price gap (yfinance) + recompute sector benchmarks — via COPY-SWAP
#       (writes a scratch copy, then atomically swaps it in; the API never stops).
#    2. MotherDuck sync → S3 upload → data-quality validation → Slack summary.
#
#  Env-aware: resolves its checkout + live DB from the script location, so the
#  same file runs correctly from ~/era-agentic (prod) or ~/era-dev (dev).
# ─────────────────────────────────────────────────────────────────

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$REPO_DIR/venv/bin/python3"
LOG_FILE="$REPO_DIR/server_update.log"
S3_BUCKET="s3://era-market-db"

# Per-env live DB + API port BY ROLE (mirrors ecosystem LOCAL_DB_PATH). NOT the
# checkout symlink — deploys reset it to the prod file, which would make a dev run
# target prod. Override with ERA_LIVE_DB if needed.
if [[ "$REPO_DIR" == *era-dev* ]]; then
    REAL_DB="${ERA_LIVE_DB:-/home/ubuntu/india_market_dev.duckdb}"; PORT=5051
else
    REAL_DB="${ERA_LIVE_DB:-/home/ubuntu/india_market.duckdb}"; PORT=5050
fi
export ERA_REOPEN_URLS="http://127.0.0.1:$PORT/internal/db/reopen"
export ERA_INTERNAL_TOKEN="$(grep -E '^ERA_INTERNAL_TOKEN=' "$REPO_DIR/.env" 2>/dev/null | head -1 | cut -d= -f2-)"

echo "" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"
echo "$(date '+%Y-%m-%d %H:%M:%S')  ERA server update starting (copy-swap; live=$REAL_DB)" >> "$LOG_FILE"

[ -x "$PYTHON" ]  || { echo "ERROR: python not found at $PYTHON" >> "$LOG_FILE"; exit 1; }
[ -f "$REAL_DB" ] || { echo "ERROR: DB not found at $REAL_DB" >> "$LOG_FILE"; exit 1; }
cd "$REPO_DIR" || exit 1

# ── Step 1: gap-fill + benchmarks via copy-swap (no API downtime) ─────
LAST_DATE=$(REAL_DB="$REAL_DB" "$PYTHON" - <<'PYEOF'
import duckdb, os
try:
    con = duckdb.connect(os.environ["REAL_DB"], read_only=True)
    row = con.execute("SELECT MAX(date) FROM prices").fetchone()
    con.close()
    print(str(row[0])[:10] if row and row[0] else "2024-07-06")
except Exception:
    print("2024-07-06")
PYEOF
)
echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/4] gap-fill from $LAST_DATE + benchmarks (copy-swap)…" >> "$LOG_FILE"

# Both writes target the scratch via $LOCAL_DB_PATH (set by swap_writer): the
# scraper resolves it through db_config; recompute takes it as a positional arg.
export PY="$PYTHON" REPO="$REPO_DIR" GAPFROM="$LAST_DATE"
"$PYTHON" "$REPO_DIR/swap_writer.py" --live "$REAL_DB" --log "$LOG_FILE" --ok-codes 0 -- \
    bash -c '"$PY" "$REPO/india_market.py" --fill-gap --gap-from "$GAPFROM" && "$PY" "$REPO/recompute_sector_benchmarks.py" "$LOCAL_DB_PATH"'
PRICE_CODE=$?

if [ $PRICE_CODE -eq 0 ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/4] gap-fill + benchmarks swapped in ✅" >> "$LOG_FILE"
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/4] copy-swap FAILED (exit $PRICE_CODE) — live DB untouched, aborting ❌" >> "$LOG_FILE"
    bash "$REPO_DIR/notify_slack.sh" "❌ ERA daily price update FAILED at copy-swap (rc=$PRICE_CODE) — live DB untouched."
    echo "════════════════════════════════════════" >> "$LOG_FILE"
    exit $PRICE_CODE
fi

# ── Step 2: Sync new price rows → MotherDuck ─────────────────────
echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/4] Syncing to MotherDuck…" >> "$LOG_FILE"
"$PYTHON" "$REPO_DIR/sync_to_motherduck.py" >> "$LOG_FILE" 2>&1
MD_CODE=$?

# ── Step 3: Upload DB → S3 ────────────────────────────────────────
echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/4] Uploading DB to S3…" >> "$LOG_FILE"
S3_CODE="skip"
if command -v aws &>/dev/null; then
    aws s3 cp "$REAL_DB" "$S3_BUCKET/india_market.duckdb" --storage-class STANDARD_IA >> "$LOG_FILE" 2>&1
    S3_CODE=$?
fi

# ── Step 4: Data-quality validation (read-only) ──
echo "$(date '+%Y-%m-%d %H:%M:%S')  [4/4] Data-quality validation…" >> "$LOG_FILE"
"$PYTHON" data_quality.py --db "$REAL_DB" --dq-db "$REPO_DIR/data_quality.duckdb" >> "$LOG_FILE" 2>&1
DQ_CODE=$?

# ── Slack summary (always) ──
LATEST=$(REAL_DB="$REAL_DB" "$PYTHON" - <<'PYEOF'
import duckdb, os
try:
    c = duckdb.connect(os.environ["REAL_DB"], read_only=True)
    d = c.execute("SELECT MAX(date) FROM prices").fetchone()[0]
    n = c.execute("SELECT COUNT(*) FROM prices WHERE date >= CURRENT_DATE - INTERVAL 7 DAY").fetchone()[0]
    c.close(); print(f"{str(d)[:10]}|{n}")
except Exception:
    print("?|?")
PYEOF
)
DQ_TXT="clean ✅"; [ "$DQ_CODE" = "2" ] && DQ_TXT="WARNINGS ⚠️"; [ "$DQ_CODE" = "3" ] && DQ_TXT="ERRORS ❌"
ICON="✅"; [ "$DQ_CODE" = "3" ] && ICON="❌"
bash "$REPO_DIR/notify_slack.sh" "$ICON ERA daily price update done (copy-swap, no downtime). Latest price date: ${LATEST%%|*} (${LATEST##*|} rows in last 7d). MotherDuck rc=${MD_CODE:-skip}, S3 rc=${S3_CODE}. Data quality: $DQ_TXT."

echo "$(date '+%Y-%m-%d %H:%M:%S')  ERA server update complete" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"
exit 0
