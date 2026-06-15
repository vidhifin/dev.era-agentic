#!/bin/bash
# Monthly financials refresh (non-destructive reconcile).
# Enqueues the `financials_reconcile` job onto this env's worker (copy-swap, no
# API downtime, role-correct DB, audited in data_runs), then posts a Slack summary.
source "$(dirname "$0")/cron_lib.sh"

echo "$(date '+%Y-%m-%d %H:%M:%S UTC')  financials refresh enqueue (role=$ERA_ROLE)"
run_job financials_reconcile
RC=$?

# ── Slack summary (always) ──
REAL_DB="$(live_db)"
CURFY=$(REAL_DB="$REAL_DB" "$PY" - <<'PYEOF'
import duckdb, datetime, os
try:
    t = datetime.date.today(); fy = t.year if t.month >= 4 else t.year - 1
    c = duckdb.connect(os.environ["REAL_DB"], read_only=True)
    cur = c.execute("SELECT COUNT(DISTINCT symbol) FROM financials WHERE quarter=0 AND year>=?", [fy]).fetchone()[0]
    c.close(); print(f"{cur}|FY{fy}")
except Exception:
    print("?|?")
PYEOF
)
ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
notify "$ICON ERA monthly financials refresh done (rc=$RC, env=$ERA_ROLE, via worker). ${CURFY%%|*} companies now at ${CURFY##*|}+."
