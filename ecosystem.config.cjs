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

const apps = role === "dev"
  ? [
      {
        name: "era-api-dev",
        script: "main.py",
        interpreter: PY,
        cwd: API_CWD,
        env: { PORT: "5051", DB_TARGET: "dev" },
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
        env: { PORT: "5050", DB_TARGET: "prod" },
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
