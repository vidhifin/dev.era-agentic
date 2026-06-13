#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  ⚠️  DEPRECATED — DO NOT USE. Kept only for history.
#
#  This was the old macOS/launchd daily job that pulled prices via the NSE
#  *bhavcopy* path (`india_market.py --update`). The live system no longer uses
#  bhavcopy for ongoing updates and does not run this script.
#
#  The ACTUAL daily pipeline is `server_update.sh`, run from the EC2 crontab
#  (`30 11 * * 1-5`), which fills prices via yfinance (`--fill-gap`, both NSE
#  `.NS` and BSE `.BO`), recomputes benchmarks, syncs MotherDuck, backs up to S3.
#  Bhavcopy now only exists as the frozen historical base already in the DB.
#  See CLAUDE.md → "Live data pipeline".
# ─────────────────────────────────────────────────────────────────
#  ERA — Daily NSE price update  (legacy)
#
#  Pipeline:
#    1. Pull latest NSE prices  →  local india_market.duckdb
#    2. Push new price rows     →  MotherDuck cloud DB
#    3. Full DB backup          →  AWS S3
# ─────────────────────────────────────────────────────────────────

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

echo "" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"
echo "$(date '+%Y-%m-%d %H:%M:%S')  ERA daily update starting (python: $PYTHON)" >> "$LOG_FILE"

cd "$SCRIPT_DIR" || exit 1

# --- Step 0: stop era-server to free the DuckDB write lock; ALWAYS restart on exit ---
echo "$(date '+%Y-%m-%d %H:%M:%S')  [0] Stopping era-server (frees DB lock)..." >> "$LOG_FILE"
pkill -f 'era-server/main.py'
for i in 1 2 3 4 5 6; do pgrep -f 'era-server/main.py' >/dev/null || break; sleep 1; done
restart_era() {
  pgrep -f 'era-server/main.py' >/dev/null && return
  cd "$SCRIPT_DIR"; nohup venv/bin/python3 era-server/main.py > era.log 2>&1 &
  sleep 4
  if pgrep -f 'era-server/main.py' >/dev/null; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [restart] era-server back up (PID $(pgrep -f 'era-server/main.py'|head -1))" >> "$LOG_FILE"
  else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [restart] era-server FAILED to start - check era.log" >> "$LOG_FILE"
  fi
}
trap restart_era EXIT

# ── Step 1: Pull latest NSE prices into local DuckDB ─────────────
echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/3] Pulling NSE prices…" >> "$LOG_FILE"
"$PYTHON" india_market.py --update >> "$LOG_FILE" 2>&1
PRICE_CODE=$?

if [ $PRICE_CODE -eq 0 ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/3] Price pull done ✅" >> "$LOG_FILE"
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [1/3] Price pull FAILED (exit $PRICE_CODE) ❌" >> "$LOG_FILE"
    echo "$(date '+%Y-%m-%d %H:%M:%S')  Aborting — skipping MotherDuck and S3 sync." >> "$LOG_FILE"
    echo "════════════════════════════════════════" >> "$LOG_FILE"
    exit $PRICE_CODE
fi

# --- Step 1b: Recompute sector benchmarks (all 7 metrics) ---
echo "$(date '+%Y-%m-%d %H:%M:%S')  [1b] Recomputing sector benchmarks..." >> "$LOG_FILE"
"$PYTHON" recompute_sector_benchmarks.py india_market.duckdb >> "$LOG_FILE" 2>&1
BENCH_CODE=$?
if [ $BENCH_CODE -eq 0 ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [1b] Sector benchmarks recomputed OK" >> "$LOG_FILE"
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [1b] Benchmark recompute FAILED (exit $BENCH_CODE) - continuing" >> "$LOG_FILE"
fi

# ── Step 2: Sync new price rows → MotherDuck ─────────────────────
echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/3] Syncing to MotherDuck…" >> "$LOG_FILE"
"$PYTHON" "$SCRIPT_DIR/era-agentic/sync_to_motherduck.py" >> "$LOG_FILE" 2>&1
MD_CODE=$?

if [ $MD_CODE -eq 0 ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/3] MotherDuck sync done ✅" >> "$LOG_FILE"
else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [2/3] MotherDuck sync FAILED (exit $MD_CODE) ⚠️" >> "$LOG_FILE"
    echo "$(date '+%Y-%m-%d %H:%M:%S')  Continuing to S3 backup anyway…" >> "$LOG_FILE"
fi

# ── Step 3: Full DB backup → AWS S3 ──────────────────────────────
# Uploads all three databases in parallel, waits for all to finish.
S3_BUCKET="s3://era-market-db"

echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] Syncing DBs to S3 ($S3_BUCKET)…" >> "$LOG_FILE"

if [ -n "$AWS" ]; then

    # ── india_market.duckdb (prices + financials) ─────────────────
    "$AWS" s3 cp "$SCRIPT_DIR/india_market.duckdb" \
        "$S3_BUCKET/india_market.duckdb" \
        --storage-class STANDARD_IA \
        >> "$LOG_FILE" 2>&1 &
    PID_MARKET=$!

    # ── era_docs.duckdb (RAG vector store — NIFTY 50 filings) ──────
    ERA_DOCS="$SCRIPT_DIR/era-agentic/era_docs.duckdb"
    if [ -f "$ERA_DOCS" ]; then
        "$AWS" s3 cp "$ERA_DOCS" \
            "$S3_BUCKET/era_docs.duckdb" \
            --storage-class STANDARD_IA \
            >> "$LOG_FILE" 2>&1 &
        PID_DOCS=$!
    else
        PID_DOCS=""
        echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] era_docs.duckdb not found — skipping" >> "$LOG_FILE"
    fi

    # ── era_user.duckdb (user + broker data) ──────────────────────
    ERA_USER="$SCRIPT_DIR/era-agentic/era_user.duckdb"
    if [ -f "$ERA_USER" ]; then
        "$AWS" s3 cp "$ERA_USER" \
            "$S3_BUCKET/era_user.duckdb" \
            --storage-class STANDARD_IA \
            >> "$LOG_FILE" 2>&1 &
        PID_USER=$!
    else
        PID_USER=""
    fi

    # ── broker_calls.duckdb — broker tables only (safe to overwrite on server) ──
    # We export ONLY the trendlyne_ids + broker_recommendations tables from
    # in_guidance.duckdb to a separate file so the server's analyst_estimates
    # (populated by in_guidance.py --build on the server) are never overwritten.
    IN_GUIDANCE="$SCRIPT_DIR/era-agentic/in_guidance.duckdb"
    BROKER_EXPORT="/tmp/era_broker_calls.duckdb"
    PID_GUIDANCE=""
    if [ -f "$IN_GUIDANCE" ]; then
        "$PYTHON" - <<'PYEOF' "$IN_GUIDANCE" "$BROKER_EXPORT" >> "$LOG_FILE" 2>&1
import sys, duckdb, shutil
src, dst = sys.argv[1], sys.argv[2]
src_con = duckdb.connect(src, read_only=True)
dst_con = duckdb.connect(dst)
for tbl in ("trendlyne_ids", "broker_recommendations"):
    try:
        rows = src_con.execute(f"SELECT * FROM {tbl}").df()
        dst_con.execute(f"DROP TABLE IF EXISTS {tbl}")
        dst_con.execute(f"CREATE TABLE {tbl} AS SELECT * FROM rows")
        print(f"  exported {tbl}: {len(rows)} rows")
    except Exception as e:
        print(f"  skipped {tbl}: {e}")
dst_con.close(); src_con.close()
PYEOF
        if [ -f "$BROKER_EXPORT" ]; then
            "$AWS" s3 cp "$BROKER_EXPORT" \
                "$S3_BUCKET/era_broker_calls.duckdb" \
                --storage-class STANDARD_IA \
                >> "$LOG_FILE" 2>&1 &
            PID_GUIDANCE=$!
        fi
    else
        echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] in_guidance.duckdb not found — skipping broker export" >> "$LOG_FILE"
    fi

    # ── Wait for all uploads ───────────────────────────────────────
    S3_OK=true

    wait $PID_MARKET
    if [ $? -ne 0 ]; then
        echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] india_market.duckdb upload FAILED ⚠️" >> "$LOG_FILE"
        S3_OK=false
    fi

    if [ -n "$PID_DOCS" ]; then
        wait $PID_DOCS
        if [ $? -ne 0 ]; then
            echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] era_docs.duckdb upload FAILED ⚠️" >> "$LOG_FILE"
            S3_OK=false
        fi
    fi

    if [ -n "$PID_USER" ]; then
        wait $PID_USER
        if [ $? -ne 0 ]; then
            echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] era_user.duckdb upload FAILED ⚠️" >> "$LOG_FILE"
            S3_OK=false
        fi
    fi

    if [ -n "$PID_GUIDANCE" ]; then
        wait $PID_GUIDANCE
        if [ $? -ne 0 ]; then
            echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] in_guidance.duckdb upload FAILED ⚠️" >> "$LOG_FILE"
            S3_OK=false
        fi
    fi

    if [ "$S3_OK" = true ]; then
        echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] All S3 uploads done ✅" >> "$LOG_FILE"
    else
        echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] One or more S3 uploads failed ⚠️" >> "$LOG_FILE"
    fi

else
    echo "$(date '+%Y-%m-%d %H:%M:%S')  [3/3] aws CLI not found — skipping S3 backup" >> "$LOG_FILE"
fi

echo "$(date '+%Y-%m-%d %H:%M:%S')  ERA daily update complete" >> "$LOG_FILE"
echo "════════════════════════════════════════" >> "$LOG_FILE"

exit 0
