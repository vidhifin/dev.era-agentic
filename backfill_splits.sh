#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  One-shot historical splits/bonuses back-fill.
#  Enqueues the `splits_bonuses` job (india_market.py --splits: Layer-1 yfinance
#  history + Layer-2 NSE/BSE bonus/split labels) onto this env's worker, which
#  runs it via copy-swap — NO API downtime, role-correct DB, audited in data_runs.
#  Then removes its own cron entry (runs exactly once). After this, the DQ
#  price_outlier check suppresses moves that coincide with a recorded split/bonus.
# ─────────────────────────────────────────────────────────────────
source "$(dirname "$0")/cron_lib.sh"

echo "$(date '+%F %T')  splits back-fill enqueue (role=$ERA_ROLE)"
run_job splits_bonuses
RC=$?

ICON="✅"; [ "$RC" = "0" ] || ICON="⚠️"
notify "$ICON ERA splits/bonuses back-fill finished (rc=$RC, env=$ERA_ROLE) — via Data-Ops worker."

# One-shot: remove this job from crontab so it doesn't repeat.
crontab -l 2>/dev/null | grep -v 'backfill_splits.sh' | crontab - 2>/dev/null || true
