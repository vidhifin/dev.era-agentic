#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  ERA — Weekly universe refresh (NSE + BSE company lists)  Cron: 0 3 * * 0
#  Picks up NEW listings. Enqueues `companies_nse` then `companies_bse` onto this
#  env's worker (each copy-swaps; no API downtime; role-correct DB; audited in
#  data_runs). NSE gates the summary; BSE is best-effort.
# ─────────────────────────────────────────────────────────────────
source "$(dirname "$0")/cron_lib.sh"

echo "$(date '+%Y-%m-%d %H:%M:%S')  universe refresh enqueue (role=$ERA_ROLE)"
run_job companies_nse
RC=$?
# BSE best-effort: a BSE-feed blip shouldn't fail the run.
run_job companies_bse || true

# ── Slack summary (always) ──
REAL_DB="$(live_db)"
UNIV=$(REAL_DB="$REAL_DB" "$PY" - <<'PYEOF'
import duckdb, os
try:
    c = duckdb.connect(os.environ["REAL_DB"], read_only=True)
    tot = c.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    nse = c.execute("SELECT COUNT(*) FROM companies WHERE exchange IS NULL OR exchange='NSE'").fetchone()[0]
    bse = c.execute("SELECT COUNT(*) FROM companies WHERE exchange='BSE'").fetchone()[0]
    c.close(); print(f"{tot}|{nse}|{bse}")
except Exception:
    print("?|?|?")
PYEOF
)
IFS='|' read -r U_TOT U_NSE U_BSE <<< "$UNIV"
ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
notify "$ICON ERA weekly universe refresh done (rc=$RC, env=$ERA_ROLE, via worker). ${U_TOT} companies (${U_NSE} NSE + ${U_BSE} BSE-only)."
