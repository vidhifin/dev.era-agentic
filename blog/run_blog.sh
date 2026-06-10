#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
# ERA Blog Automation — Daily Runner
# Called by cron twice a day to generate and publish one blog post.
# Logs go to:  blog/logs/YYYY-MM-DD.log
# ─────────────────────────────────────────────────────────────────────────────

# Always run from the directory this script lives in
cd "$(dirname "$0")"

# Create logs directory if it doesn't exist
mkdir -p logs

LOG_FILE="logs/$(date +%Y-%m-%d).log"

echo "" >> "$LOG_FILE"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" >> "$LOG_FILE"
echo "▶  ERA Blog run started at $(date '+%Y-%m-%d %H:%M:%S %Z')" >> "$LOG_FILE"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" >> "$LOG_FILE"

# Use virtualenv if it exists, otherwise system python3
if [ -f "venv/bin/activate" ]; then
    source venv/bin/activate
fi

# Run the blog agent — all output goes to the daily log
python3 blog_agent.py >> "$LOG_FILE" 2>&1
EXIT_CODE=$?

if [ $EXIT_CODE -eq 0 ]; then
    echo "✅  Run finished successfully at $(date '+%H:%M:%S')" >> "$LOG_FILE"
else
    echo "❌  Run failed (exit code $EXIT_CODE) at $(date '+%H:%M:%S')" >> "$LOG_FILE"
fi

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" >> "$LOG_FILE"
