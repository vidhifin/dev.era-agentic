#!/usr/bin/env bash
# deploy_sector_hub.sh — one-shot deploy for Sector Hub feature
# Run from: /Users/mukulpandit/Desktop/ERA/era-agentic/
# Usage:  bash deploy_sector_hub.sh

set -euo pipefail

KEY="$HOME/Downloads/era-key.pem"
EC2="ubuntu@13.204.77.2"
LOCAL="$(cd "$(dirname "$0")" && pwd)/era-server"
REMOTE="/home/ubuntu/era-agentic/era-server"

echo "▶ Copying new/updated files to EC2..."
scp -i "$KEY" \
  "$LOCAL/nse_calendar_scraper.py" \
  "$LOCAL/macro_web_scraper.py" \
  "$LOCAL/sector_hub_route.py" \
  "$LOCAL/era_cron_setup.sh" \
  "$EC2:$REMOTE/"

echo "▶ Making scripts executable..."
ssh -i "$KEY" "$EC2" "chmod +x $REMOTE/era_cron_setup.sh"

echo "▶ Running initial NSE calendar scrape (may take 10–30s)..."
ssh -i "$KEY" "$EC2" "cd $REMOTE && python3 nse_calendar_scraper.py 2>&1 | tail -20"

echo "▶ Running initial macro web scrape (may take 30–60s)..."
ssh -i "$KEY" "$EC2" "cd $REMOTE && python3 macro_web_scraper.py 2>&1 | tail -20"

echo "▶ Installing cron jobs..."
ssh -i "$KEY" "$EC2" "bash $REMOTE/era_cron_setup.sh"

echo "▶ Restarting ERA API (pm2)..."
ssh -i "$KEY" "$EC2" "pm2 restart era-api && pm2 status era-api"

echo "▶ Pushing to GitHub..."
cd "$(dirname "$0")" && git push origin main

echo ""
echo "✅ Sector Hub deployed successfully!"
echo "   Dashboard: http://13.204.77.2:5000"
echo "   NSE calendar logs: /home/ubuntu/era-logs/nse_calendar.log"
echo "   Macro web logs:    /home/ubuntu/era-logs/macro_web.log"
