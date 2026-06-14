#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  Nightly THROTTLED, CHUNKED financials refresh.
#  Enqueues the `financials_refresh` job (india_market.py --refresh-chunk) onto
#  this env's worker: re-scrapes one IP-safe chunk of companies below the latest
#  FY (most-behind first), converging the whole universe over several nights
#  WITHOUT tripping Screener's rate limit. Then enqueues a `data_quality` pass to
#  reconcile the DQ panel. Both run via the worker (copy-swap, role-correct DB,
#  no API downtime, audited in data_runs).
#
#  RECURRING, not one-shot: it self-limits (companies that reach the latest FY
#  drop out; an attempts ledger avoids re-hammering unrecoverable ones), so once
#  the universe is current each run is a quick no-op. Leave it scheduled.
#
#  Schedule (off-hours, after the daily price update):
#     30 22 * * *  bash /home/ubuntu/era-dev/refresh_chunk.sh
#  Tune throughput with CHUNK_SIZE / CHUNK_DELAY below.
# ─────────────────────────────────────────────────────────────────
source "$(dirname "$0")/cron_lib.sh"
CHUNK_SIZE="${CHUNK_SIZE:-300}"
CHUNK_DELAY="${CHUNK_DELAY:-2.5}"

echo "$(date '+%F %T')  chunked refresh enqueue (size=$CHUNK_SIZE delay=$CHUNK_DELAY role=$ERA_ROLE)"
run_job financials_refresh --chunk-size "$CHUNK_SIZE" --chunk-delay "$CHUNK_DELAY"
RC=$?

# Reconcile the DQ panel (read-only job; resolves now-fixed stale issues).
run_job data_quality || true

ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
notify "$ICON ERA nightly chunked financials refresh finished (rc=$RC, env=$ERA_ROLE) — via Data-Ops worker."
