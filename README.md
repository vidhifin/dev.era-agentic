# ERA — Indian Equity Research Platform

ERA is a hyper-personalised analytics platform for NSE-listed Indian equities:
30 years of prices, full financials, valuation models, promise-vs-delivery scoring,
document Q&A (RAG), macro analysis, screening and AI research — served by a FastAPI
backend over a Next.js app.

> The legacy single-file dashboard (`stock_analyzer.html` + `stock_server.py`, on the
> `main` branch) is being retired. This README documents the **current stack**
> (`development` branch): a Next.js frontend + FastAPI backend with app data on
> Postgres and bulk analytics on DuckDB. For the legacy data-builder pipeline see
> [`CLAUDE.md`](./CLAUDE.md).

---

## Architecture at a glance

```
                              ┌───────────────────────────────────────────────┐
   Browser ──── HTTPS ───────▶│  nginx (vhosts)                                │
                              │   era-app.fintervue.com   → prod web :3000     │
                              │   era-dev.fintervue.com   → dev  web :3001     │
                              └───────────────┬───────────────────────────────┘
                                              │
                       ┌──────────────────────┴───────────────────────┐
                       ▼                                               ▼
        ┌──────────────────────────┐                    ┌──────────────────────────┐
        │  Next.js 16 (App Router)  │   /api  /auth      │  FastAPI (uvicorn)        │
        │  era-web-prod  :3000      │  /promise-score    │  era-api-prod  :5050      │
        │  era-web-dev   :3001      │ ─── proxied ─────▶ │  era-api-dev   :5051      │
        │  (rewrites in next.config)│   (BACKEND_URL)    │  22 routers (see below)   │
        └──────────────────────────┘                    └─────────────┬────────────┘
                                                                       │
                                   ┌───────────────────────────────────┼───────────────────────┐
                                   ▼                                   ▼                         ▼
                       ┌────────────────────┐            ┌──────────────────────┐   ┌────────────────────────┐
                       │  PostgreSQL (RDS)   │            │  DuckDB — analytics  │   │  DuckDB — RAG           │
                       │  APP / TXN DATA +   │            │  india_market.duckdb │   │  era_docs.duckdb        │
                       │  shared LLM caches  │            │  in_guidance.duckdb  │   │  (read-only)            │
                       │  (SQLAlchemy +      │            │  (read-only, shared) │   │                         │
                       │   Alembic)          │            └──────────────────────┘   └────────────────────────┘
                       └────────────────────┘
```

**Two environments, one box.** A single `r7g.large` EC2 host runs **dev** and **prod**
side by side under pm2 (4 processes). They differ only by `PORT` + `DB_TARGET`:

| pm2 process    | role        | port | env                 |
|----------------|-------------|------|---------------------|
| `era-api-prod` | FastAPI     | 5050 | `DB_TARGET=prod`    |
| `era-api-dev`  | FastAPI     | 5051 | `DB_TARGET=dev`     |
| `era-web-prod` | Next.js     | 3000 | prod build          |
| `era-web-dev`  | Next.js     | 3001 | dev build           |

Both API processes open the **same DuckDB files read-only** (analytics are immutable
at request time); app/transactional data is isolated per environment in separate
Postgres databases.

---

## Sitemap (frontend routes)

Frontend lives in `frontend/` (Next.js App Router). Public/marketing pages are
SEO-eligible (static); the authenticated app is client-rendered.

### Public / marketing
| Route | Purpose |
|---|---|
| `/` | Landing page |
| `/about` · `/careers` · `/press` · `/blog` | Company pages |
| `/features` · `/how-it-works` · `/integrations` · `/pricing` | Product pages |
| `/faq` · `/security` | Info pages |
| `/privacy` · `/terms` · `/cookies` | Legal |
| `/login` · `/signup` · `/forgot-password` | Auth |
| `/sitemap.xml` · `/robots.txt` | SEO |

### Authenticated app
| Route | View | Key endpoints |
|---|---|---|
| `/dashboard` | Stock view — price, P/E, metrics, **shareholding bars, D/E, cash, dividend yield, stock-vs-index chart**, ERA Intelligence, AI Analyst Friend, Peer Lens, Sector analysis | `/api/stock/{t}`, `/api/quarterly/{t}`, `/api/index-cmp/{t}`, `/api/era/*` |
| `/dashboard/profile` | User / investor DNA profile | `/api/era/profile` |
| `/screener` | NL stock screener + **Investment Discovery** (strategies & investor styles) | `/api/screen`, `/api/strategies`, `/api/investors` |
| `/valuation` | DCF / relative / SOTP / assumptions + ERA Intelligence | `/api/valuation/*`, `/api/sotp/*` |
| `/sectors` · `/sectors/[sector]` | Sector hub — overview, top companies, compare, calendar, macro | `/api/sector-hub/*`, `/api/sector-comparison/{t}` |
| `/macro` | Macro Explorer — multi-metric overlay + scenario / surprise | `/api/macro`, `/api/macro/scenario`, `/api/macro/surprise` |
| `/signals` | Market signals — breadth + earnings-yield spread | `/api/market/breadth`, `/api/market/ey-spread` |
| `/recommendations` | ERA picks with IV / MOS / reasoning | `/api/recommendations` |
| `/reports` | **Promise Score** (auto-seeds ticker) + **Document Q&A** (RAG, upload, URL ingest) | `/promise-score/{sym}`, `/api/doc-chat*` |
| `/learn` | Learning hub — long-form articles + FAQ | static content |
| `/news` | Market / global / stock news | `/api/my-stock-news`, news routes |
| `/ai-research` | Conversational AI research | `/api/era/chat` |
| `/watchlist` | User watchlists | `/api/watchlists` |
| `/broker` | Zerodha broker connection | `/api/broker/*`, `/auth/*` |
| `/admin` | Admin dashboard (analytics, waitlist) | `/api/analytics/*` |

---

## Backend (`era-server/`)

FastAPI app (`main.py`, `ERA Unified Server`) mounting **22 routers**:

| Router | Mounts | Backed by |
|---|---|---|
| `user_auth_route` | `/auth/*`, WebAuthn | Postgres (`users`, `otp_codes`, `webauthn_credentials`) |
| `google_auth_route` | Google OAuth | Postgres (`user_profiles`) |
| `db_routes` | `/api/stock`, `/api/quarterly`, `/api/symbols`, `/api/sector-comparison`, `/api/index-cmp`, `/api/portfolio*` | DuckDB `india_market` |
| `chat_route` | `/api/era/*` (chat, intelligence, profile) | Postgres + DuckDB + Anthropic |
| `valuation_route` | `/api/valuation/*` | DuckDB `india_market` |
| `sotp_segments_route` | `/api/sotp/*` | DuckDB |
| `sector_hub_route` | `/api/sector-hub/*` | DuckDB |
| `macro_analysis_route` | `/api/macro*` | Postgres (`macro_indicators`, `macro_narratives`) |
| `screen_route` | `/api/screen` | DuckDB + LLM translation |
| `investor_discovery_route` | `/api/strategies`, `/api/investors` | static + DuckDB |
| `recommendations_route` | `/api/recommendations*` | Postgres (`recommendations`) + DuckDB prices |
| `doc_chat_route` | `/api/doc-chat*` (Q&A, upload, ingest-url) | DuckDB `era_docs` (RAG) + OpenAI/Anthropic |
| `promise_score_route` | `/promise-score/{sym}` | DuckDB `era_docs` + LLM |
| `guidance_route` | `/api/guidance/*` | DuckDB `in_guidance` |
| `analytics_route` | `/api/analytics/*` | Postgres (`events`) |
| `feedback_route` | `/api/feedback` | Postgres (`feedback`) |
| `waitlist_route` | `/api/waitlist*` | Postgres (`waitlist`, `waitlist_actions`) |
| `watchlist_route` | `/api/watchlists*` | Postgres (`watchlists`, `watchlist_stocks`) |
| `broker_connect_route` · `zerodha_oauth` | `/api/broker/*`, Zerodha OAuth | Postgres (`broker_connections`, `oauth_states`, `broker_app_config`) |
| `analyst_friend_route` | `/api/analyst/*` | DuckDB + LLM |
| `nse_ingest_route` | NSE calendar ingest | Postgres (`nse_events`, `scrape_meta`) |

---

## Databases

App/transactional data lives in **PostgreSQL** (typed SQLAlchemy 2.0 models +
Alembic migrations); bulk analytics and RAG live in **DuckDB** files (read-only at
request time).

### PostgreSQL — app / transactional data
Managed via `era-server/db/` (`base.py`, `engine.py`, `models.py`) + Alembic
(`era-server/alembic/`). URL resolution in `engine.py`:

1. `DATABASE_URL` (explicit, e.g. RDS) — wins if set
2. else `DATABASE_URL_{DB_TARGET}` where `DB_TARGET` ∈ `dev` | `prod`

**Tables (29):**

| Group | Tables |
|---|---|
| Auth | `users`, `otp_codes`, `webauthn_credentials` |
| Chat | `chat_sessions`, `chat_messages`, `era_conversations` |
| Investor DNA | `era_investor_profiles`, `era_behavioral_traits`, `era_stock_views` |
| Portfolio | `era_portfolio_snapshots`, `era_portfolio_health_snapshots` |
| Events / context | `era_event_alerts`, `user_stock_context`, `user_search_history` |
| Profiles | `user_profiles` |
| Waitlist | `waitlist`, `waitlist_actions` |
| Broker | `broker_connections`, `broker_app_config`, `oauth_states` |
| Recommendations | `recommendations` |
| Feedback | `feedback` |
| Analytics | `events` |
| Watchlist | `watchlists`, `watchlist_stocks` |
| **Shared — universal data + caches** | `macro_indicators`, `macro_narratives`, `nse_events`, `scrape_meta`, `news_summaries`, `news_stock_links`, `news_ingest_log`, `gap_stories` |

> **Shared, DB_TARGET-independent.** These live in **one** physical DB (default: the
> prod DB, override with `CACHE_DATABASE_URL`) via `db.engine.resolve_cache_url()`, so
> dev and prod read/write a single copy. They hold **universal** content (not per-user):
> macro indicators (IMF/World Bank/RBI) + the NSE corporate calendar are scraped **once**
> and read by both envs (via `CacheSessionLocal`); `gap_stories` caches "why the gap?"
> narratives. (Per-user event *alerts* in `era_event_alerts` stay per-env.)
>
> **Unified news pipeline** (`news_pipeline.py`): every article is fetched once and
> analyzed once (deduped by `url_hash` **and** normalized `title_key` + Jaccard, so a
> story syndicated across outlets isn't re-sent to the LLM), in **batched** passes →
> `news_summaries` (summary, theme, impact, timeframe, insight, tags). Articles are
> linked to NSE stocks in `news_stock_links` (per-stock impact direction; `impact_score`
> reserved for future quantitative scoring). `news_ingest_log` tracks per-symbol
> last-attempt time for the lazy 6h refresh TTL. Triggers: market/global on an hourly
> market-hours cron; saved (watchlist∪portfolio) + top-20-traded daily; long-tail
> stocks lazily on demand. Endpoints (`/api/market-news`, `/api/global-news`,
> `/api/my-stock-news`) are thin reads over this store.

### DuckDB — analytics & RAG (read-only, shared dev+prod)

| File | Purpose | Key tables |
|---|---|---|
| `india_market.duckdb` | Prices, financials, shareholding, corporate actions, sector benchmarks, index data | `companies`, `prices`, `financials`, `shareholding`, `corporate_actions`, `sector_benchmarks`, `index_prices`, `index_constituents`, `index_metadata` |
| `era_docs.duckdb` | RAG store — embedded chunks of annual reports / concalls / uploads | doc chunks + embeddings + `query_log` |
| `in_guidance.duckdb` | Management guidance / analyst estimates / broker reports (read-only batch data) | guidance records |

> News summaries and "why the gap?" narratives used to live in read-write DuckDB
> files (`news_cache.duckdb`, `gap_story_cache.duckdb`); they were migrated to the
> shared Postgres tables `news_summaries` / `gap_stories` (see above) so both API
> processes can write concurrently.

> `india_market.duckdb` is the analytics core (~9.5M price rows, ~24.8k financial
> records across 2,360 companies). It is built/maintained by the legacy
> `india_market.py` pipeline documented in [`CLAUDE.md`](./CLAUDE.md).

---

## Deployment & CI

- **Host:** single `r7g.large` (Graviton/arm64) EC2 box running dev + prod.
- **Domains:** `era-app.fintervue.com` (prod) · `era-dev.fintervue.com` (dev), fronted by nginx.
- **Process manager:** pm2 via [`ecosystem.config.cjs`](./ecosystem.config.cjs) (4 procs above).
- **CI:** [`.github/workflows/deploy-r7g.yml`](./.github/workflows/deploy-r7g.yml) on push to
  `development`:
  1. SSH to box, `git reset --hard origin/development`
  2. `pip install -r requirements.txt`
  3. `alembic upgrade head` for **both** dev and prod DBs (idempotent, expand-then-contract)
  4. Frontend **clean install + build** (`rm -rf node_modules package-lock.json && npm install && npm run build`)
     — required because the committed lockfile can't pin Tailwind v4's arm64 native deps
  5. `pm2 reload ecosystem.config.cjs --update-env`

> **arm64 note:** CI uses `npm install` (not `npm ci`) so linux-arm64 native deps
> resolve on the Graviton box. See `CLAUDE.md` / project memory for the lockfile gotcha.

### Frontend ↔ backend wiring
`frontend/next.config.mjs` rewrites proxy to the backend (`BACKEND_URL`, default
`http://127.0.0.1:5050`):

| Source | Destination |
|---|---|
| `/api/:path*` | `${BACKEND_URL}/api/:path*` |
| `/auth/:path*` | `${BACKEND_URL}/auth/:path*` |
| `/promise-score/:path*` | `${BACKEND_URL}/promise-score/:path*` |

The frontend API client (`frontend/lib/api.ts`) uses relative paths so there is no
CORS and no base URL to configure; the JWT (`localStorage["era_token"]`) is attached
as a Bearer token when present.

---

## Local development

```bash
# Backend (FastAPI on :5050, dev Postgres)
cd era-server
pip install -r requirements.txt
DB_TARGET=dev alembic -c alembic.ini upgrade head   # apply migrations
DB_TARGET=dev PORT=5050 python main.py

# Frontend (Next.js on :3001, proxies /api → :5050)
cd frontend
npm install
BACKEND_URL=http://127.0.0.1:5050 npm run dev -- -p 3001
```

DuckDB analytics files are not committed; point the backend at them via the
`LOCAL_DB_PATH` env var (see `era-server/.env`). Routes degrade gracefully (HTTP 503)
when a DuckDB file is absent.
