// Data-Ops job worker — SEPARATE pm2 ecosystem (Phase 1: pipeline isolation).
//
// The worker has its OWN deploy lifecycle, decoupled from the website (api/web):
//   • a WEBSITE deploy runs `pm2 startOrReload ecosystem.config.cjs` (api+web only)
//     and never touches the worker — so a frontend/backend push can't interrupt an
//     in-flight data job (e.g. a multi-hour ingest).
//   • the WORKER is (re)started from THIS file (`pm2 startOrReload ecosystem.worker.cjs`)
//     only when pipeline code changed (deploy-{dev,prod}.yml), via a graceful drain.
//
// Same role-from-checkout-path inference as ecosystem.config.cjs. ONE per env
// (instances:1) → single DuckDB writer. Drains the data_runs queue via copy-swap.
const path = require("path");

const ROOT = __dirname;
const role = process.env.ERA_ROLE
  || (ROOT.split(path.sep).includes("era-dev") ? "dev" : "prod");

const PY      = path.join(ROOT, "venv/bin/python");
const API_CWD = path.join(ROOT, "era-server");
const LIVE_DB = process.env.ERA_LIVE_DB
  || (role === "dev" ? "/home/ubuntu/india_market_dev.duckdb"
                     : "/home/ubuntu/india_market.duckdb");
const PORT = role === "dev" ? "5051" : "5050";

module.exports = {
  apps: [
    {
      name: `era-data-worker-${role}`,
      script: "data_worker.py",
      interpreter: PY,
      cwd: API_CWD,
      instances: 1,
      env: {
        ERA_ROLE: role,
        DB_TARGET: role,
        LOCAL_DB_PATH: LIVE_DB,
        ERA_REOPEN_URLS: `http://127.0.0.1:${PORT}/internal/db/reopen`,
      },
      autorestart: true,
      max_restarts: 10,
      // pm2 sends SIGINT then SIGKILLs after kill_timeout. The worker GRACEFULLY
      // DRAINS on that signal (stops claiming, lets in-flight jobs finish up to
      // ERA_WORKER_DRAIN_TIMEOUT=60s, then exits) — kill_timeout must exceed the
      // drain window or pm2 would hard-kill mid-drain. 75s = 60s drain + buffer.
      kill_timeout: 75000,
    },
  ],
};
