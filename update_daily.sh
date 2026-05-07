#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  ERA — Daily NSE price update
#  Runs automatically at 5:00 PM IST via launchd (com.era.daily-update.plist).
#  Also safe to call manually:  bash update_daily.sh
#
#  Pipeline:
#    1. Pull latest NSE prices  →  local india_market.duckdb
#    2. Push new price rows     →  MotherDuck cloud DB
#    3. Full DB backup          →  AWS S3
# ─────────────────────────────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_FILE="$SCRIPT_DIR/update_daily.log"
PYTHON=""

# ── Find Python (conda first, then system) ───────────────────────
for candidate in \
    "$HOME/opt/anaconda3/bin/python3" \
    "$HOME/anaconda3/bin/python3" \
    "$HOME/miniconda3/bin/python3" \
    "/opt/anaconda3/bin/python3" \
    "/usr/local/bin/python3" \
    "/usr/bin/python3"; do
    if [ -x "$candidate" ]; then
        PYTHON="$candidate"
        break
    fi
done

if [ -z "$PYTHON" ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  ERROR: python3 not found" >> "$LOG_FILE"
    exit 1
fi

# ── Find AWS CLI ─────────────────────────────────────────────────
AWS=""
for candidate in \
    "/usr/local/bin/aws" \
    "/usr/bin/aws" \
    "$HOME/.local/bin/aws" \
    "/opt/homebrew/bin/aws"; do
    if [ -x "$candidate" ]; then
        AWS="$candidate"
        break
    fi
done

echo "" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"
echo "$(date '+%Y-%m-%d %H:%M:%S')  ERA daily update starting (python: $PYTHON)" >> "$LOG_FILE"

cd "$SCRIPT_DIR" || exit 1

# ── Step 1: Pull latest NSE prices into local DuckDB ─────────────
echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/3] Pulling NSE prices…" >> "$LOG_FILE"
"$PYTHON" india_market.py --update >> "$LOG_FILE" 2>&1
PRICE_CODE=$?

if [ $PRICE_CODE -eq 0 ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/3] Price pull done ✅" >> "$LOG_FILE"
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/3] Price pull FAILED (exit $PRICE_CODE) ❌" >> "$LOG_FILE"
    echo "$(date '+%Y-%m-%d %H:%M:%S')  Aborting — skipping MotherDuck and S3 sync." >> "$LOG_FILE"
    echo "════════════════════════════════════════" >> "$LOG_FILE"
    exit $PRICE_CODE
fi

# ── Step 2: Sync new price rows → MotherDuck ─────────────────────
echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/3] Syncing to MotherDuck…" >> "$LOG_FILE"
"$PYTHON" "$SCRIPT_DIR/era-agentic/sync_to_motherduck.py" >> "$LOG_FILE" 2>&1
MD_CODE=$?

if [ $MD_CODE -eq 0 ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/3] MotherDuck sync done ✅" >> "$LOG_FILE"
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/3] MotherDuck sync FAILED (exit $MD_CODE) ⚠️" >> "$LOG_FILE"
    echo "$(date '+%Y-%m-%d %H:%M:%S')  Continuing to S3 backup anyway…" >> "$LOG_FILE"
fi

# ── Step 3: Full DB backup → AWS S3 ──────────────────────────────
S3_PATH="s3://era-market-db/india_market.duckdb"
DB_PATH="$SCRIPT_DIR/india_market.duckdb"

echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] Syncing DB to S3 ($S3_PATH)…" >> "$LOG_FILE"

if [ -n "$AWS" ]; then
    "$AWS" s3 cp "$DB_PATH" "$S3_PATH" \
        --storage-class STANDARD_IA \
        >> "$LOG_FILE" 2>&1
    S3_CODE=$?
    if [ $S3_CODE -eq 0 ]; then
        echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] S3 backup done ✅" >> "$LOG_FILE"
    else
        echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] S3 backup FAILED (exit $S3_CODE) ⚠️" >> "$LOG_FILE"
    fi
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] aws CLI not found — skipping S3 backup" >> "$LOG_FILE"
fi

echo "$(date '+%Y-%m-%d %H:%M:%S')  ERA daily update complete" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"

exit 0
