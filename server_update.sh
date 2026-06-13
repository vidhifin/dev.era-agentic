#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  ERA — Server daily price update
#  Cron: 30 11 * * 1-5  (5:00 PM IST, Mon–Fri)
#
#  Pipeline:
#    1. Fill price gap from last available date → today  (yfinance)
#    2. Upload india_market.duckdb → S3
# ─────────────────────────────────────────────────────────────────

REPO_DIR="/home/ubuntu/era-agentic"
DB_PATH="$REPO_DIR/india_market.duckdb"
PYTHON="$REPO_DIR/venv/bin/python3"
LOG_FILE="$REPO_DIR/server_update.log"
S3_BUCKET="s3://era-market-db"
# pm2 app(s) holding a DuckDB read-lock that must be stopped before writing.
# New server runs two API procs (dev+prod) sharing one DB; old box used "era-api".
PM2_APPS="era-api-dev era-api-prod"

echo "" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"
echo "$(date '+%Y-%m-%d %H:%M:%S IST')  ERA server update starting" >> "$LOG_FILE"

# ── Sanity checks ─────────────────────────────────────────────────
if [ ! -x "$PYTHON" ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  ERROR: Python not found at $PYTHON" >> "$LOG_FILE"
    exit 1
fi

if [ ! -f "$DB_PATH" ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  ERROR: DB not found at $DB_PATH" >> "$LOG_FILE"
    exit 1
fi

# ── Step 1: Fill price gap from last available date → today ───────
echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/2] Filling price gap…" >> "$LOG_FILE"

# Compute last available date in DB
LAST_DATE=$("$PYTHON" - <<'PYEOF'
import duckdb, sys
try:
    con = duckdb.connect("/home/ubuntu/era-agentic/india_market.duckdb", read_only=True)
    row = con.execute("SELECT MAX(date) FROM prices").fetchone()
    con.close()
    print(str(row[0])[:10] if row and row[0] else "2024-07-06")
except Exception as e:
    print("2024-07-06")
PYEOF
)

echo "$(date '+%Y-%m-%d %H:%M:%S')  DB latest date: $LAST_DATE" >> "$LOG_FILE"

cd "$REPO_DIR" || exit 1

# Stop ERA server so DuckDB lock is released.
# Wait (up to ~30s) for era-api to actually release the write lock — its
# in-process scheduler threads can delay shutdown well past a fixed 2s, which
# otherwise causes "Conflicting lock" failures on the price write below.
echo "$(date '+%Y-%m-%d %H:%M:%S')  Stopping ERA server…" >> "$LOG_FILE"
pm2 stop $PM2_APPS >> "$LOG_FILE" 2>&1
if command -v fuser >/dev/null 2>&1; then
    for _i in $(seq 1 15); do
        fuser "$DB_PATH" >/dev/null 2>&1 || break
        sleep 2
    done
else
    sleep 10
fi

"$PYTHON" india_market.py --fill-gap --gap-from "$LAST_DATE" >> "$LOG_FILE" 2>&1
PRICE_CODE=$?

# --- Recompute sector benchmarks (all 7) while server is stopped (DB lock free) ---
echo "$(date '+%Y-%m-%d %H:%M:%S')  [1b] Recomputing sector benchmarks..." >> "$LOG_FILE"
"$PYTHON" recompute_sector_benchmarks.py "$DB_PATH" >> "$LOG_FILE" 2>&1 \
  && echo "$(date '+%Y-%m-%d %H:%M:%S')  [1b] Sector benchmarks recomputed OK" >> "$LOG_FILE" \
  || echo "$(date '+%Y-%m-%d %H:%M:%S')  [1b] Benchmark recompute FAILED - continuing" >> "$LOG_FILE"

# Always restart ERA server
echo "$(date '+%Y-%m-%d %H:%M:%S')  Restarting ERA server…" >> "$LOG_FILE"
pm2 restart $PM2_APPS >> "$LOG_FILE" 2>&1

if [ $PRICE_CODE -eq 0 ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/3] Price gap fill done ✅" >> "$LOG_FILE"
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/3] Price gap fill FAILED (exit $PRICE_CODE) ❌" >> "$LOG_FILE"
    echo "$(date '+%Y-%m-%d %H:%M:%S')  Aborting — skipping MotherDuck sync and S3 upload." >> "$LOG_FILE"
    echo "════════════════════════════════════════" >> "$LOG_FILE"
    exit $PRICE_CODE
fi

# ── Step 2: Sync new price rows → MotherDuck ─────────────────────
echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/3] Syncing to MotherDuck…" >> "$LOG_FILE"
"$PYTHON" "$REPO_DIR/sync_to_motherduck.py" >> "$LOG_FILE" 2>&1
MD_CODE=$?
if [ $MD_CODE -eq 0 ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/3] MotherDuck sync done ✅" >> "$LOG_FILE"
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/3] MotherDuck sync FAILED (exit $MD_CODE) ⚠️  — continuing to S3" >> "$LOG_FILE"
fi

# ── Step 3: Upload DB → S3 ────────────────────────────────────────
echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] Uploading DB to S3…" >> "$LOG_FILE"

if command -v aws &>/dev/null; then
    aws s3 cp "$DB_PATH" "$S3_BUCKET/india_market.duckdb" \
        --storage-class STANDARD_IA >> "$LOG_FILE" 2>&1
    S3_CODE=$?

    if [ $S3_CODE -eq 0 ]; then
        echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] S3 upload done ✅" >> "$LOG_FILE"
    else
        echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] S3 upload FAILED (exit $S3_CODE) ⚠️" >> "$LOG_FILE"
    fi
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] aws CLI not found — skipping S3 upload" >> "$LOG_FILE"
fi

# ── Step 4: Data-quality validation (read-only; flags missing/stale/wrong data) ──
# Reads india_market.duckdb read-only and writes flags to data_quality.duckdb, so
# it's safe to run with the API up. Non-fatal: we log the verdict and (if set)
# alert, but never abort the pipeline on it.
echo "$(date '+%Y-%m-%d %H:%M:%S')  [4/4] Data-quality validation…" >> "$LOG_FILE"
"$PYTHON" data_quality.py --db "$DB_PATH" --dq-db "$REPO_DIR/data_quality.duckdb" >> "$LOG_FILE" 2>&1
DQ_CODE=$?
case "$DQ_CODE" in
  0) echo "$(date '+%Y-%m-%d %H:%M:%S')  [4/4] Data quality: clean ✅" >> "$LOG_FILE" ;;
  2) echo "$(date '+%Y-%m-%d %H:%M:%S')  [4/4] Data quality: WARNINGS ⚠️  (see report above)" >> "$LOG_FILE" ;;
  3) echo "$(date '+%Y-%m-%d %H:%M:%S')  [4/4] Data quality: ERRORS ❌  (see report above)" >> "$LOG_FILE"
     # Optional alert: if ERA_ALERT_WEBHOOK is set, post a one-line heads-up.
     if [ -n "$ERA_ALERT_WEBHOOK" ]; then
       curl -s -m 10 -X POST -H 'Content-Type: application/json' \
         -d "{\"text\":\"ERA data-quality ERRORS in daily update — check server_update.log on $(hostname)\"}" \
         "$ERA_ALERT_WEBHOOK" >/dev/null 2>&1 || true
     fi ;;
  *) echo "$(date '+%Y-%m-%d %H:%M:%S')  [4/4] Data quality: run failed (exit $DQ_CODE)" >> "$LOG_FILE" ;;
esac

# ── Slack summary (always — so we have proof the auto-run happened) ──
LATEST=$("$PYTHON" - <<'PYEOF'
import duckdb
try:
    c = duckdb.connect("/home/ubuntu/era-agentic/india_market.duckdb", read_only=True)
    d = c.execute("SELECT MAX(date) FROM prices").fetchone()[0]
    n = c.execute("SELECT COUNT(*) FROM prices WHERE date >= CURRENT_DATE - INTERVAL 7 DAY").fetchone()[0]
    c.close(); print(f"{str(d)[:10]}|{n}")
except Exception:
    print("?|?")
PYEOF
)
DQ_TXT="clean ✅"; [ "$DQ_CODE" = "2" ] && DQ_TXT="WARNINGS ⚠️"; [ "$DQ_CODE" = "3" ] && DQ_TXT="ERRORS ❌"
ICON="✅"; [ "$DQ_CODE" = "3" ] && ICON="❌"
bash "$REPO_DIR/notify_slack.sh" "$ICON ERA daily price update done. Latest price date: ${LATEST%%|*} (${LATEST##*|} rows in last 7d). MotherDuck rc=${MD_CODE:-skip}, S3 rc=${S3_CODE:-skip}. Data quality: $DQ_TXT."

echo "$(date '+%Y-%m-%d %H:%M:%S')  ERA server update complete" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"
exit 0
