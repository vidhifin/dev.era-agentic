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

# ── Run update ───────────────────────────────────────────────────
echo "$(date '+%Y-%m-%d %H:%M:%S')  Starting daily update (python: $PYTHON)" >> "$LOG_FILE"

cd "$SCRIPT_DIR" || exit 1
"$PYTHON" india_market.py --update >> "$LOG_FILE" 2>&1
EXIT_CODE=$?

echo "$(date '+%Y-%m-%d %H:%M:%S')  Done (exit $EXIT_CODE)" >> "$LOG_FILE"
echo "────────────────────────────────────────" >> "$LOG_FILE"

exit $EXIT_CODE
