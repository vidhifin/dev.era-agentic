#!/bin/bash
# ─────────────────────────────────────────────────────────────────
#  Shared Slack notifier for ERA cron jobs → #era-data-quality.
#
#  Cron runs with a bare environment, so we read ERA_ALERT_WEBHOOK from the
#  .env next to this script (the same file data_quality.py loads) rather than
#  relying on the shell env. No-op (exit 0) if no webhook is configured, so
#  callers never fail because Slack isn't set up.
#
#  Usage:  notify_slack.sh "message text"
#  The message is JSON-escaped via python (handles quotes/newlines safely).
# ─────────────────────────────────────────────────────────────────
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOOK="${ERA_ALERT_WEBHOOK:-$(grep -E '^ERA_ALERT_WEBHOOK=' "$DIR/.env" 2>/dev/null | head -1 | cut -d= -f2-)}"
[ -z "$HOOK" ] && exit 0

MSG="${1:-(no message)}"
PY="$DIR/venv/bin/python3"; [ -x "$PY" ] || PY="python3"
PAYLOAD=$(MSG="$MSG" "$PY" -c 'import json,os; print(json.dumps({"text": os.environ["MSG"]}))' 2>/dev/null) \
    || PAYLOAD="{\"text\":\"$MSG\"}"

curl -s -m 10 -X POST -H 'Content-type: application/json' --data "$PAYLOAD" "$HOOK" >/dev/null 2>&1 || true
