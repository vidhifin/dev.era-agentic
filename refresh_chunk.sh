#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  Nightly THROTTLED, CHUNKED financials refresh.
#  Re-scrapes one IP-safe chunk of companies below the latest FY (most-behind
#  first) via `india_market.py --refresh-chunk`. Designed to converge the whole
#  universe to its latest FY over several nights WITHOUT tripping Screener's
#  rate limit — the opposite of a single bulk burst (which got the box IP-blocked).
#
#  Unlike backfill_splits.sh / rescrape_stale.sh this is RECURRING, not one-shot:
#  it self-limits (companies that reach the latest FY drop out; an attempts ledger
#  avoids re-hammering unrecoverable ones), so once the universe is current each
#  run is a quick no-op. Leave it scheduled as ongoing maintenance.
#
#  Stops the API for the DuckDB write lock, scrapes the chunk, recomputes
#  benchmarks, restarts, then reconciles the DQ panel. Runs from ~/era-dev.
#
#  Schedule (off-hours, after the daily price update):
#     30 22 * * *  bash /home/ubuntu/era-dev/refresh_chunk.sh
#  Tune throughput with CHUNK_SIZE / CHUNK_DELAY below.
# ─────────────────────────────────────────────────────────────────
REPO=/home/ubuntu/era-dev
DB=/home/ubuntu/india_market.duckdb
PY="$REPO/venv/bin/python3"
LOG="$REPO/refresh_chunk.log"
PM2_APPS="era-api-dev era-api-prod"
CHUNK_SIZE="${CHUNK_SIZE:-300}"
CHUNK_DELAY="${CHUNK_DELAY:-2.5}"

echo "" >> "$LOG"; echo "$(date '+%F %T')  chunked refresh starting (size=$CHUNK_SIZE delay=$CHUNK_DELAY)" >> "$LOG"
cd "$REPO" || exit 1

pm2 stop $PM2_APPS >> "$LOG" 2>&1
if command -v fuser >/dev/null 2>&1; then
  for _i in $(seq 1 15); do fuser "$DB" >/dev/null 2>&1 || break; sleep 2; done
else
  sleep 8
fi

"$PY" india_market.py --refresh-chunk --chunk-size "$CHUNK_SIZE" --chunk-delay "$CHUNK_DELAY" >> "$LOG" 2>&1
RC=$?

pm2 restart $PM2_APPS >> "$LOG" 2>&1

# Reconcile the DQ panel (resolves now-fixed stale issues).
"$PY" data_quality.py --db "$REPO/india_market.duckdb" --dq-db "$REPO/data_quality.duckdb" \
    --trigger manual --no-alert >> "$LOG" 2>&1 || true

echo "$(date '+%F %T')  chunked refresh done (rc=$RC)" >> "$LOG"

# ── Slack summary (always) ── pull the chunk line we just logged.
CHUNK_LINE=$(grep -E 'Chunked refresh|chunk done|nothing to do' "$LOG" | tail -1)
ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
bash "$REPO/notify_slack.sh" "$ICON ERA nightly chunked financials refresh done (rc=$RC). ${CHUNK_LINE:-no chunk line logged}"
