#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  ERA — Weekly Trendlyne broker recommendation refresh
#  Runs automatically every Monday at 7:00 AM IST via launchd.
#  Also safe to call manually:  bash scrape_trendlyne.sh
#
#  Pipeline:
#    1. Fetch broker reports  →  era-agentic/in_guidance.duckdb
#  (skips ID discovery — uses the 435 IDs already stored)
# ─────────────────────────────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_FILE="$SCRIPT_DIR/trendlyne_scraper.log"
PYTHON=""

# ── Find Python (venv first, then conda, then system) ────────────
for candidate in \
    "$SCRIPT_DIR/venv/bin/python3" \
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

echo "" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"
echo "$(date '+%Y-%m-%d %H:%M:%S')  Trendlyne broker scrape starting (python: $PYTHON)" >> "$LOG_FILE"

cd "$SCRIPT_DIR" || exit 1

# ── Fetch broker reports for all known companies ──────────────────
# --reports-only skips ID discovery (IDs already in in_guidance.duckdb)
echo "$(date '+%Y-%m-%d %H:%M:%S')  Fetching broker reports…" >> "$LOG_FILE"
"$PYTHON" trendlyne_scraper.py --fetch-reports >> "$LOG_FILE" 2>&1
EXIT_CODE=$?

if [ $EXIT_CODE -eq 0 ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  Broker scrape done ✅" >> "$LOG_FILE"
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  Broker scrape FAILED (exit $EXIT_CODE) ❌" >> "$LOG_FILE"
fi

echo "$(date '+%Y-%m-%d %H:%M:%S')  Trendlyne scrape complete" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"

exit $EXIT_CODE
