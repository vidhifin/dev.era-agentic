// ERA deployment — branch-per-environment, two checkouts on one r7g box:
//   ~/era-agentic  (tracks main)        → era-api-prod :5050 / era-web-prod :3000 → intrynsic.ai
//   ~/era-dev      (tracks development) → era-api-dev  :5051 / era-web-dev  :3001 → dev.intrynsic.ai
//
// ONE committed file serves both checkouts: the role is inferred from the
// checkout directory (a path containing "era-dev" → dev, else prod), and can be
// overridden with ERA_ROLE=dev|prod. Each checkout uses its own venv + frontend
// build. DB_TARGET selects the RDS database (era_dev vs era_prod); the analytics
// DuckDB files are shared read-only (symlinked into each checkout).
//
// main.py loads era-server/.env then era-server/.env.{dev,prod} on top — that's
// where the SEPARATE dev/prod Google OAuth creds live (gitignored). No secrets
// in this committed file. See memory: project-intrynsic-domain-migration.
const path = require("path");

const ROOT = __dirname;
const role = process.env.ERA_ROLE
  || (ROOT.split(path.sep).includes("era-dev") ? "dev" : "prod");

const PY      = path.join(ROOT, "venv/bin/python");
const API_CWD = path.join(ROOT, "era-server");
const WEB_CWD = path.join(ROOT, "frontend");

// Per-env analytics DB. era-server/.env is a SHARED symlink (dev↔prod) and pins
// LOCAL_DB_PATH to the prod file, so we set the per-env path here in the process
// env (which wins over load_dotenv(override=False)). Dev gets its OWN copy so
// triggered writes/edits never touch prod. Override with ERA_LIVE_DB if needed.
const LIVE_DB = process.env.ERA_LIVE_DB
  || (role === "dev" ? "/home/ubuntu/india_market_dev.duckdb"
                     : "/home/ubuntu/india_market.duckdb");

// NOTE: the Data-Ops job worker lives in a SEPARATE file (ecosystem.worker.cjs) so
// it has its OWN deploy lifecycle (Phase 1 — pipeline isolation). A website deploy
// runs `pm2 startOrReload ecosystem.config.cjs` (api+web ONLY) and never touches the
// worker, so a frontend/backend push can't interrupt an in-flight data job. The
// worker is (re)started from ecosystem.worker.cjs only when pipeline code changes.

const apps = role === "dev"
  ? [
      {
        name: "era-api-dev",
        script: "main.py",
        interpreter: PY,
        cwd: API_CWD,
        env: { PORT: "5051", DB_TARGET: "dev", LOCAL_DB_PATH: LIVE_DB },
        autorestart: true,
        max_restarts: 10,
      },
      {
        name: "era-web-dev",
        script: "npm",
        args: "run start -- -p 3001 -H 127.0.0.1",
        cwd: WEB_CWD,
        env: { NODE_ENV: "production" },
        autorestart: true,
      },
    ]
  : [
      {
        name: "era-api-prod",
        script: "main.py",
        interpreter: PY,
        cwd: API_CWD,
        env: { PORT: "5050", DB_TARGET: "prod", LOCAL_DB_PATH: LIVE_DB },
        autorestart: true,
        max_restarts: 10,
      },
      {
        name: "era-web-prod",
        script: "npm",
        args: "run start -- -p 3000 -H 127.0.0.1",
        cwd: WEB_CWD,
        env: { NODE_ENV: "production" },
        autorestart: true,
      },
    ];

module.exports = { apps };
