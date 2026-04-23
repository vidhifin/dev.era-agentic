#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  ERA — Daily NSE price update
#  Runs automatically at 9:00 PM IST via launchd.
#  Also safe to call manually:  bash update_daily.sh
# ─────────────────────────────────────────────────────────────────

# Resolve the directory this script lives in (works regardless of CWD)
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

# ── Run price update ─────────────────────────────────────────────
echo "$(date '+%Y-%m-%d %H:%M:%S')  Starting daily update (python: $PYTHON)" >> "$LOG_FILE"

cd "$SCRIPT_DIR" || exit 1
"$PYTHON" india_market.py --update >> "$LOG_FILE" 2>&1
EXIT_CODE=$?

echo "$(date '+%Y-%m-%d %H:%M:%S')  Price update done (exit $EXIT_CODE)" >> "$LOG_FILE"

# ── Sync DB to S3 (only if price update succeeded) ───────────────
S3_PATH="s3://era-market-db/india_market.duckdb"
DB_PATH="$SCRIPT_DIR/india_market.duckdb"

if [ $EXIT_CODE -eq 0 ]; then
    if [ -n "$AWS" ]; then
        echo "$(date '+%Y-%m-%d %H:%M:%S')  Syncing DB to $S3_PATH …" >> "$LOG_FILE"
        "$AWS" s3 cp "$DB_PATH" "$S3_PATH" \
            --storage-class STANDARD_IA \
            >> "$LOG_FILE" 2>&1
        S3_CODE=$?
        if [ $S3_CODE -eq 0 ]; then
            echo "$(date '+%Y-%m-%d %H:%M:%S')  S3 sync complete ✅" >> "$LOG_FILE"
        else
            echo "$(date '+%Y-%m-%d %H:%M:%S')  S3 sync FAILED (exit $S3_CODE) ⚠️" >> "$LOG_FILE"
        fi
    else
        echo "$(date '+%Y-%m-%d %H:%M:%S')  aws CLI not found — skipping S3 sync" >> "$LOG_FILE"
    fi
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  Price update failed — skipping S3 sync" >> "$LOG_FILE"
fi

echo "────────────────────────────────────────" >> "$LOG_FILE"

exit $EXIT_CODE
