#!/bin/bash
# Semi-annual AMFI Large/Mid/Small cap refresh.
# Enqueues the `cap_refresh` job onto this env's worker (copy-swap, no API
# downtime, role-correct DB, audited in data_runs), then uploads the swapped-in
# file to S3 and posts a Slack summary.
source "$(dirname "$0")/cron_lib.sh"

echo "$(date -u '+%F %T')  cap refresh enqueue (role=$ERA_ROLE)"
run_job cap_refresh
RC=$?

REAL_DB="$(live_db)"
[ $RC -eq 0 ] && command -v aws >/dev/null 2>&1 && \
    aws s3 cp "$REAL_DB" s3://era-market-db/india_market.duckdb 2>&1

# ── Slack summary (always) ──
CAPS=$(REAL_DB="$REAL_DB" "$PY" - <<'PYEOF'
import duckdb, os
try:
    c = duckdb.connect(os.environ["REAL_DB"], read_only=True)
    rows = c.execute("SELECT cap_category, COUNT(*) FROM companies WHERE cap_category IS NOT NULL GROUP BY cap_category ORDER BY 1").fetchall()
    c.close(); print(", ".join(f"{k}:{v}" for k, v in rows) or "none")
except Exception:
    print("?")
PYEOF
)
ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
notify "$ICON ERA semi-annual cap refresh done (rc=$RC, env=$ERA_ROLE, via worker). Cap categories — $CAPS."
