#!/usr/bin/env bash
# era_cron_setup.sh — install ERA cron jobs on EC2
# Run once: bash era_cron_setup.sh
# Safe to re-run; uses a labelled block to avoid duplicates.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$(which python3)"
LOG_DIR="/home/ubuntu/era-logs"
mkdir -p "$LOG_DIR"

echo "[era-cron] Script dir : $SCRIPT_DIR"
echo "[era-cron] Python     : $PYTHON"
echo "[era-cron] Log dir    : $LOG_DIR"

# ── Build the cron lines ──────────────────────────────────────────────────────
# NSE Calendar scraper: every 6 hours on weekdays (Mon–Fri), 6 AM–midnight IST
#   6 AM, 12 PM, 6 PM, 12 AM IST  →  00:30, 06:30, 12:30, 18:30 UTC
NSE_CRON="30 0,6,12,18 * * 1-5  cd $SCRIPT_DIR && $PYTHON nse_calendar_scraper.py >> $LOG_DIR/nse_calendar.log 2>&1"

# Macro web scraper: once daily at 6 AM IST (00:30 UTC) — also weekdays
MACRO_CRON="35 0 * * 1-5  cd $SCRIPT_DIR && $PYTHON macro_web_scraper.py >> $LOG_DIR/macro_web.log 2>&1"

<<<<<<< Updated upstream
# Weekly picks engine (Pipeline 2): every Monday at 8 AM IST (02:30 UTC)
# run_weekly_picks.py has its own Monday + NSE-holiday guard — safe to run weekly.
WEEKLY_PICKS_CRON="30 2 * * 1  cd $SCRIPT_DIR && $PYTHON run_weekly_picks.py >> $LOG_DIR/weekly_picks.log 2>&1"
=======
# Indian investor portfolio refresh — quarterly, 25th of Jan/Apr/Jul/Oct at 02:00 IST (20:30 UTC prev day)
# BSE disclosure deadline = 21 days after quarter-end; 25th gives 4-day buffer
# Jan 25 → Q3 (Oct-Dec)  |  Apr 25 → Q4 (Jan-Mar)  |  Jul 25 → Q1 (Apr-Jun)  |  Oct 25 → Q2 (Jul-Sep)
INDIAN_PTF_CRON="30 20 24 1,4,7,10 *  cd $SCRIPT_DIR && $PYTHON refresh_indian_portfolios.py >> $LOG_DIR/indian_portfolios.log 2>&1"
>>>>>>> Stashed changes

# ── Inject into crontab (idempotent block) ────────────────────────────────────
MARKER_START="# === ERA auto-generated crons START ==="
MARKER_END="# === ERA auto-generated crons END ==="

# Strip any previous block
CURRENT=$(crontab -l 2>/dev/null || true)
STRIPPED=$(echo "$CURRENT" | \
  awk "/$MARKER_START/{found=1} !found{print} /$MARKER_END/{found=0}" || true)

NEW_BLOCK="$MARKER_START
$NSE_CRON
$MACRO_CRON
<<<<<<< Updated upstream
$WEEKLY_PICKS_CRON
=======
$INDIAN_PTF_CRON
>>>>>>> Stashed changes
$MARKER_END"

(echo "$STRIPPED"; echo "$NEW_BLOCK") | crontab -

echo "[era-cron] Crontab installed. Current crontab:"
crontab -l
echo ""
echo "[era-cron] Done. Logs will appear in $LOG_DIR/"
