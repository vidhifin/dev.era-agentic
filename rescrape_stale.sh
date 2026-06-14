#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  One-shot re-scrape of recoverable STALE financials (priced cos with a
#  cap_category whose latest annual year < FY2025). Selects the stale set
#  (read-only) then enqueues a `financials_refresh` job SCOPED to those symbols
#  onto this env's worker, which re-scrapes them via the IP-safe chunked path and
#  copy-swaps the result in — NO API downtime, role-correct DB, audited in
#  data_runs. Then a `data_quality` pass reconciles the panel. One-shot:
#  removes its own cron entry afterwards.
# ─────────────────────────────────────────────────────────────────
source "$(dirname "$0")/cron_lib.sh"

SYMS="/tmp/rescrape_stale_${ERA_ROLE}.symbols"
echo "$(date '+%F %T')  stale re-scrape: selecting recoverable-stale set (role=$ERA_ROLE)"

# Read-only selection against THIS role's live DB (no write, no API stop).
"$PY" - "$SYMS" <<'PY'
import sys, duckdb, db_config
out = sys.argv[1]
c = duckdb.connect(db_config.resolve_live_db(), read_only=True)
rows = c.execute("""
  SELECT co.symbol FROM companies co JOIN financials f ON f.symbol=co.symbol AND f.quarter=0
  WHERE co.cap_category IS NOT NULL
    AND co.symbol IN (SELECT DISTINCT symbol FROM prices WHERE date>=CURRENT_DATE-INTERVAL 400 DAY)
  GROUP BY co.symbol HAVING MAX(f.year) < 2025
""").fetchall()
c.close()
with open(out, "w") as fh:
    fh.write("\n".join(r[0] for r in rows))
print(f"recoverable stale: {len(rows)}")
PY

N=$(grep -c . "$SYMS" 2>/dev/null || echo 0)
if [ "$N" = "0" ]; then
  notify "✅ ERA stale re-scrape: nothing recoverable (env=$ERA_ROLE) — skipped."
else
  # Re-scrape exactly the stale set in one large chunk via the worker.
  run_job financials_refresh --symbols-file "$SYMS" --chunk-size "$N" --chunk-delay 2.5
  RC=$?
  run_job data_quality || true
  ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
  notify "$ICON ERA stale re-scrape finished ($N companies, rc=$RC, env=$ERA_ROLE) — via Data-Ops worker."
fi

# One-shot: remove this job from crontab so it doesn't repeat.
crontab -l 2>/dev/null | grep -v 'rescrape_stale.sh' | crontab - 2>/dev/null || true
