#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  Generic cron wrapper → posts a Slack summary (#era-data-quality) for any job.
#  Used for the era-server python crons (calendar/macro/picks/portfolios) that
#  aren't .sh scripts, so they too report when they auto-run.
#
#  Usage:
#    cron_notify.sh [--fail-only] "<label>" "<logfile|->" <command> [args...]
#
#    --fail-only   only post to Slack when the job exits non-zero (use for
#                  high-frequency jobs so success runs stay quiet).
#    <logfile>     append the command's output here AND tail it into the summary;
#                  "-" captures the command's own stdout/stderr instead.
#
#  Inherits CWD from the caller (so a preceding `cd …` still applies). No-op on
#  Slack if no webhook is configured (notify_slack.sh handles that). Exits rc.
# ─────────────────────────────────────────────────────────────────
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

FAIL_ONLY=0
if [ "$1" = "--fail-only" ]; then FAIL_ONLY=1; shift; fi
LABEL="$1"; LOGF="$2"; shift 2

START=$(date +%s)
if [ "$LOGF" = "-" ]; then
    OUT=$("$@" 2>&1); RC=$?
    TAIL=$(printf '%s\n' "$OUT" | tail -3 | tr '\n' ' ')
else
    "$@" >> "$LOGF" 2>&1; RC=$?
    TAIL=$(tail -3 "$LOGF" 2>/dev/null | tr '\n' ' ')
fi
DUR=$(( $(date +%s) - START ))

if [ "$FAIL_ONLY" = "1" ] && [ "$RC" = "0" ]; then
    exit 0
fi

ICON="✅"; [ "$RC" = "0" ] || ICON="❌"
bash "$DIR/notify_slack.sh" "$ICON ERA ${LABEL} done (rc=${RC}, ${DUR}s). ${TAIL}"
exit $RC
