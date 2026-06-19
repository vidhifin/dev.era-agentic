#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  ERA — Server daily price update  (Cron: 30 11 * * 1-5, 5 PM IST)
#
#  Pipeline (all DB writes go through this env's Data-Ops worker → copy-swap →
#  role-correct DB → audited in data_runs; no API downtime, no hardcoded paths):
#    1. price_fill_gap  (yfinance gap-fill)         — worker job
#    2. benchmarks      (recompute sector medians)  — worker job
#    3. MotherDuck sync → S3 upload → data_quality pass → Slack summary
# ─────────────────────────────────────────────────────────────────
source "$(dirname "$0")/cron_lib.sh"
S3_BUCKET="s3://era-market-db"

echo "$(date '+%Y-%m-%d %H:%M:%S')  ERA server update starting (role=$ERA_ROLE)"

# Only fill from the current last price date (NOT the 2024-07-06 default, which
# would refetch ~2 years every day). Read-only against this role's live DB.
LAST_DATE=$(REAL_DB="$(live_db)" "$PY" - <<'PYEOF'
import duckdb, os
try:
    con = duckdb.connect(os.environ["REAL_DB"], read_only=True)
    row = con.execute("SELECT MAX(date) FROM prices").fetchone(); con.close()
    print(str(row[0])[:10] if row and row[0] else "2024-07-06")
except Exception:
    print("2024-07-06")
PYEOF
)

# ── Step 1: price gap-fill (worker copy-swap) ── gates the rest.
run_job price_fill_gap --date-from "$LAST_DATE"
PRICE_CODE=$?
if [ $PRICE_CODE -ne 0 ]; then
    notify "❌ ERA daily price update FAILED at gap-fill (rc=$PRICE_CODE, env=$ERA_ROLE) — live DB untouched."
    exit $PRICE_CODE
fi

# ── Step 2: recompute sector benchmarks (worker copy-swap; non-fatal) ──
run_job benchmarks || true

# ── Step 2b: refresh macro market data (USD/INR, Nifty, Sensex, crude, gold, VIX)
#    for the home-page marquee + Macro Explorer (worker copy-swap; non-fatal) ──
run_job macro_refresh || true

# Subsequent read-only side-tasks resolve the now-live (swapped-in) file.
REAL_DB="$(live_db)"
export LOCAL_DB_PATH="$REAL_DB"

# ── Step 3: sync new price rows → MotherDuck ──
"$PY" "$REPO/sync_to_motherduck.py" 2>&1
MD_CODE=$?

# ── Step 4: versioned DB backup → S3 (worker db_backup job) ──
#    Replaces the old single-file `aws s3 cp india_market.duckdb` overwrite with a
#    timestamped, restorable backup + manifest row (keep last 7), audited in
#    data_runs. The worker posts its own Slack summary for this job.
run_job db_backup --param db=india_market --param keep=7
S3_CODE=$?

# ── Step 5: data-quality validation (read-only worker job) ──
run_job data_quality
DQ_CODE=$?

# ── Slack summary (always) ──
LATEST=$(REAL_DB="$REAL_DB" "$PY" - <<'PYEOF'
import duckdb, os
try:
    c = duckdb.connect(os.environ["REAL_DB"], read_only=True)
    d = c.execute("SELECT MAX(date) FROM prices").fetchone()[0]
    n = c.execute("SELECT COUNT(*) FROM prices WHERE date >= CURRENT_DATE - INTERVAL 7 DAY").fetchone()[0]
    c.close(); print(f"{str(d)[:10]}|{n}")
except Exception:
    print("?|?")
PYEOF
)
DQ_TXT="clean/with-warnings ✅"; [ "$DQ_CODE" != "0" ] && DQ_TXT="ERRORS ❌"
ICON="✅"; [ "$DQ_CODE" != "0" ] && ICON="❌"
notify "$ICON ERA daily price update done (env=$ERA_ROLE, via worker, no downtime). Latest price date: ${LATEST%%|*} (${LATEST##*|} rows in last 7d). MotherDuck rc=${MD_CODE:-skip}, S3 rc=${S3_CODE}. Data quality: $DQ_TXT."

echo "$(date '+%Y-%m-%d %H:%M:%S')  ERA server update complete"
