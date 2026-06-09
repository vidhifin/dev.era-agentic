#!/bin/bash
# Semi-annual AMFI Large/Mid/Small cap refresh. Stops API procs to free the
# DuckDB write lock, runs cap_refresh.py, restarts, then uploads DB to S3.
REPO=/home/ubuntu/era-agentic; PY=$REPO/venv/bin/python3
DB=$REPO/india_market.duckdb; LOG=/home/ubuntu/era-logs/cap_refresh.log
PM2_APPS="era-api-dev era-api-prod"
cd "$REPO" || exit 1
echo "$(date -u '+%F %T')  cap refresh START" >> "$LOG"
pm2 stop $PM2_APPS >> "$LOG" 2>&1
if command -v fuser >/dev/null 2>&1; then for i in $(seq 1 15); do fuser "$DB" >/dev/null 2>&1 || break; sleep 2; done; fi
$PY cap_refresh.py >> "$LOG" 2>&1; RC=$?
pm2 restart $PM2_APPS >> "$LOG" 2>&1
[ $RC -eq 0 ] && aws s3 cp "$DB" s3://era-market-db/india_market.duckdb >> "$LOG" 2>&1
echo "$(date -u '+%F %T')  cap refresh DONE rc=$RC" >> "$LOG"
