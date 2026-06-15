#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  Shared preamble for ERA maintenance crons. `source` this, then call:
#       run_job <job_type> [trigger_job.py flags…]
#
#  It does the ONE role decision (from the checkout location — a stable path, NOT
#  the deploy symlink that once redirected a dev run at prod) and enqueues through
#  trigger_job.py. That is the single write path: trigger_job → data_runs queue →
#  the per-env worker → swap_writer.copy_swap → the role-correct DB
#  (db_config.resolve_live_db). No cron resolves a DB path, stops the API, or
#  writes in place; every run is audited in `data_runs` (who/when/output).
#
#  Override the role explicitly with `ERA_ROLE=dev|prod` before sourcing.
# ─────────────────────────────────────────────────────────────────

# REPO + caller name = the directory / basename of the script that sourced us.
REPO="$(cd "$(dirname "${BASH_SOURCE[1]}")" && pwd)"
ERA_CALLER="$(basename "${BASH_SOURCE[1]}")"
PY="$REPO/venv/bin/python3"

# Role: explicit env wins; else derive from the checkout dir (…era-dev… → dev).
if [ -z "$ERA_ROLE" ]; then
  case "$REPO" in
    *era-dev*) ERA_ROLE=dev ;;
    *)         ERA_ROLE=prod ;;
  esac
fi
export ERA_ROLE

# Enqueue one job and block until it finishes (worker drives execution).
# Passes --confirm-prod-write unconditionally; trigger_job only enforces it for
# the prod role, so this is a no-op on dev and the explicit "yes, prod" on prod.
run_job() {
  local job="$1"; shift
  "$PY" "$REPO/trigger_job.py" "$job" \
      --name "$ERA_CALLER" --wait --confirm-prod-write "$@"
}

# Read-only helper: resolve the live DB path for THIS role (for select-only reads).
# Run from $REPO so `import db_config` resolves regardless of the cron's cwd.
live_db() { ( cd "$REPO" && "$PY" -c "import db_config; print(db_config.resolve_live_db())" ); }

notify() { bash "$REPO/notify_slack.sh" "$@" 2>/dev/null || true; }
