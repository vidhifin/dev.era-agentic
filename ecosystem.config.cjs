// ERA single-host deployment: dev + prod on one box, sharing the same DuckDB
// files (opened read-only). Backends differ only by PORT + DB_TARGET, which
// selects the RDS database (era_dev vs era_prod). Frontends are two Next
// instances; nginx routes /api per-vhost to the matching backend.
//
// DB_TARGET also drives the per-environment env overlay: main.py loads
// era-server/.env then era-server/.env.{dev,prod} on top. That's where the
// SEPARATE dev/prod Google OAuth client creds live (gitignored) — no secrets
// in this committed file.
module.exports = {
  apps: [
    {
      name: "era-api-prod",
      script: "main.py",
      interpreter: "/home/ubuntu/era-agentic/venv/bin/python",
      cwd: "/home/ubuntu/era-agentic/era-server",
      env: { PORT: "5050", DB_TARGET: "prod" },
      autorestart: true,
      max_restarts: 10,
    },
    {
      name: "era-api-dev",
      script: "main.py",
      interpreter: "/home/ubuntu/era-agentic/venv/bin/python",
      cwd: "/home/ubuntu/era-agentic/era-server",
      env: { PORT: "5051", DB_TARGET: "dev" },
      autorestart: true,
      max_restarts: 10,
    },
    {
      name: "era-web-prod",
      script: "npm",
      args: "run start -- -p 3000 -H 127.0.0.1",
      cwd: "/home/ubuntu/era-agentic/frontend",
      env: { NODE_ENV: "production" },
      autorestart: true,
    },
    {
      name: "era-web-dev",
      script: "npm",
      args: "run start -- -p 3001 -H 127.0.0.1",
      cwd: "/home/ubuntu/era-agentic/frontend",
      env: { NODE_ENV: "production" },
      autorestart: true,
    },
  ],
};
