#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  One-shot re-scrape of recoverable STALE financials (priced cos with a
#  cap_category whose latest annual year < FY2025). Uses the fixed scraper
#  (most-recent source) + exponential backoff (`_screener_get`), so the earlier
#  IP-block under burst load doesn't recur. Stops the API for the DuckDB write
#  lock, re-scrapes, recomputes benchmarks, runs a DQ pass, restarts, then
#  removes its own cron entry. Runs from ~/era-dev (has the fixes).
#  Scheduled off-hours so Screener's IP block has cooled.
# ─────────────────────────────────────────────────────────────────
REPO=/home/ubuntu/era-dev
DB=/home/ubuntu/india_market.duckdb
PY="$REPO/venv/bin/python3"
LOG="$REPO/rescrape_stale.log"
PM2_APPS="era-api-dev era-api-prod"

echo "" >> "$LOG"; echo "$(date '+%F %T')  stale re-scrape starting" >> "$LOG"
cd "$REPO" || exit 1

pm2 stop $PM2_APPS >> "$LOG" 2>&1
if command -v fuser >/dev/null 2>&1; then
  for _i in $(seq 1 15); do fuser "$DB" >/dev/null 2>&1 || break; sleep 2; done
else
  sleep 8
fi

"$PY" - >> "$LOG" 2>&1 <<'PY'
import duckdb, india_market as im
c = duckdb.connect("/home/ubuntu/india_market.duckdb", read_only=True)
stale = [r[0] for r in c.execute("""
  SELECT co.symbol FROM companies co JOIN financials f ON f.symbol=co.symbol AND f.quarter=0
  WHERE co.cap_category IS NOT NULL
    AND co.symbol IN (SELECT DISTINCT symbol FROM prices WHERE date>=CURRENT_DATE-INTERVAL 400 DAY)
  GROUP BY co.symbol HAVING MAX(f.year) < 2025
""").fetchall()]
c.close()
print(f"recoverable stale: {len(stale)}", flush=True)
im.init_db(); im.build_financials(stale, force=True); im.populate_sector_benchmarks()
print("re-scrape done", flush=True)
PY

pm2 restart $PM2_APPS >> "$LOG" 2>&1

# Reconcile the DQ panel (resolves now-fixed stale issues).
"$PY" data_quality.py --db "$REPO/india_market.duckdb" --dq-db "$REPO/data_quality.duckdb" \
    --trigger manual --no-alert >> "$LOG" 2>&1 || true

# Post a one-line result summary to Slack (#era-data-quality) so the outcome is
# visible even if no one is watching. Webhook read from .env (cron has a bare env).
HOOK=$(grep -E '^ERA_ALERT_WEBHOOK=' "$REPO/.env" 2>/dev/null | head -1 | cut -d= -f2-)
if [ -n "$HOOK" ]; then
  SUMMARY=$("$PY" - <<'PYS'
import duckdb
c = duckdb.connect("/home/ubuntu/india_market.duckdb", read_only=True)
def yr(s):
    r = c.execute("SELECT MAX(year) FROM financials WHERE symbol=? AND quarter=0", [s]).fetchone()
    return f"FY{r[0]}" if r and r[0] else "—"
stale = c.execute("""SELECT COUNT(*) FROM (
  SELECT co.symbol FROM companies co JOIN financials f ON f.symbol=co.symbol AND f.quarter=0
  WHERE co.cap_category IS NOT NULL
    AND co.symbol IN (SELECT DISTINCT symbol FROM prices WHERE date>=CURRENT_DATE-INTERVAL 400 DAY)
  GROUP BY co.symbol HAVING MAX(f.year) < 2025)""").fetchone()[0]
c.close()
print(f"recoverable stale (FY<2025): {stale}  |  COLPAL {yr('COLPAL')} · AUBANK {yr('AUBANK')} · ALKYLAMINE {yr('ALKYLAMINE')}")
PYS
)
  curl -s -X POST -H 'Content-type: application/json' \
    --data "{\"text\":\":robot_face: ERA stale re-scrape finished. ${SUMMARY}  ( <https://dev.intrynsic.ai/admin/data-quality|DQ panel> )\"}" \
    "$HOOK" >> "$LOG" 2>&1
fi

echo "$(date '+%F %T')  stale re-scrape complete" >> "$LOG"
crontab -l 2>/dev/null | grep -v 'rescrape_stale.sh' | crontab - 2>/dev/null || true
