#!/usr/bin/env bash
# Local test runner: starts era-server in background, runs pytest, kills server.
# Flags:
#   --include-prod   also run tests/backend/test_prod_health.py against era.fintervue.com
#   --seed-db        use tests/fixtures/seed.duckdb instead of india_market.duckdb (CI parity)
#   --skip-e2e       skip Playwright frontend tests (useful if browsers aren't installed)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

# Pick Python: prefer the repo's .venv (in case activate is stale or unsourced).
# Falls back to whatever `python3` is on PATH.
if [[ -x "$REPO_ROOT/.venv/bin/python3" ]]; then
  PY="$REPO_ROOT/.venv/bin/python3"
else
  PY="python3"
fi
echo "==> Using interpreter: $PY"

INCLUDE_PROD=0
USE_SEED_DB=0
SKIP_E2E=0
for arg in "$@"; do
  case "$arg" in
    --include-prod) INCLUDE_PROD=1 ;;
    --seed-db)      USE_SEED_DB=1 ;;
    --skip-e2e)     SKIP_E2E=1 ;;
    *) echo "unknown flag: $arg" >&2; exit 2 ;;
  esac
done

# Pick the DB the server will see. era-server/db_connection.py reads LOCAL_DB_PATH;
# explicitly clear MOTHERDUCK_TOKEN (empty, not unset — otherwise era-server's
# load_dotenv() will re-set it from .env and we'd hit the shared remote DB).
export MOTHERDUCK_TOKEN=
if [[ "$USE_SEED_DB" == "1" ]]; then
  if [[ ! -f tests/fixtures/seed.duckdb ]]; then
    echo "ERROR: tests/fixtures/seed.duckdb not found. Build it with:" >&2
    echo "       python3 scripts/build_seed_db.py" >&2
    exit 1
  fi
  export LOCAL_DB_PATH="$REPO_ROOT/tests/fixtures/seed.duckdb"
  export TEST_SKIP_FRESHNESS=1   # seed DB is a frozen snapshot
  echo "==> Using seed DB: $LOCAL_DB_PATH"
fi

# Start the FastAPI server in the background.
# Default to port 5060 (not 5050) so we don't collide with a dev server
# the user may already be running. Override with PORT=5050 if you want
# to test against a different port.
PORT="${PORT:-5060}"
LIVE_URL="http://localhost:${PORT}"
export LIVE_SERVER_URL="$LIVE_URL"

echo "==> Starting era-server on ${LIVE_URL}"
LOG_FILE="$(mktemp -t era-server.XXXXXX).log"
( cd era-server && "$PY" -m uvicorn main:app --host 0.0.0.0 --port "$PORT" --log-level warning ) > "$LOG_FILE" 2>&1 &
SERVER_PID=$!

cleanup() {
  echo "==> Stopping server (pid $SERVER_PID)"
  kill "$SERVER_PID" 2>/dev/null || true
  wait "$SERVER_PID" 2>/dev/null || true
}
trap cleanup EXIT

# Poll /health until ready (max 30s).
echo -n "==> Waiting for /health "
for _ in $(seq 1 30); do
  if curl -sf -m 5 "${LIVE_URL}/health" > /dev/null 2>&1; then
    echo "ready"
    break
  fi
  echo -n "."
  sleep 1
done

if ! curl -sf -m 5 "${LIVE_URL}/health" > /dev/null 2>&1; then
  echo
  echo "ERROR: server did not become ready in 30s. Log tail:" >&2
  tail -50 "$LOG_FILE" >&2
  exit 1
fi

# Build pytest invocation.
PYTEST_ARGS=("-c" "tests/pytest.ini" "tests/")
if [[ "$INCLUDE_PROD" == "1" ]]; then
  export TEST_PROD=1
  echo "==> Including prod-health tests"
fi
if [[ "$SKIP_E2E" == "1" ]]; then
  PYTEST_ARGS+=("--ignore=tests/frontend/test_dashboard_e2e.py")
  echo "==> Skipping Playwright E2E"
fi

echo "==> Running pytest"
set +e
"$PY" -m pytest "${PYTEST_ARGS[@]}"
EXIT=$?
set -e

echo
echo "==> Latest CSV: $(ls -t test-results/*.csv 2>/dev/null | head -1)"
exit "$EXIT"
