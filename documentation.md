# era-agentic: Full Pipeline & Architecture Documentation

## Overview
The `era-agentic` repository is a comprehensive local Indian stock market analytics platform and AI-agentic document research system. It ingests, processes, and stores vast amounts of financial data (prices, fundamentals) and textual data (annual reports, concalls, announcements) to provide a rich valuation and chat interface.

The system is built on **DuckDB** for fast local analytics, **Flask** for backend serving, and **vanilla HTML/JS** with Plotly for the frontend dashboard. It heavily leverages **OpenAI** embeddings for document search.

## 1. Directory & File Structure

### Core Systems
- **Market Data Builder**: `india_market.py` – The heart of the fundamentals database. It handles fetching NSE price history and scraping Screener.in for financial statements.
- **Backend API**: `stock_server.py` – A Flask REST API (port 5050) that serves data from DuckDB to the frontend. Uses in-memory caching.
- **Frontend Dashboards**:
  - `stock_analyzer.html`: The primary valuation dashboard with Plotly charts.
  - `era_chat.html`, `macro_analysis.html`, `valuation.html`, `landing.html`, etc.
- **Document Ingestion System (Agentic RAG)**:
  - `batch_ingest.py`: Multi-threaded script to download NSE PDFs, extract text, chunk it, embed via OpenAI, and store in DuckDB.
  - `ingest_company.py`: Single company document ingestion.
  - `ingest_bulk.py`, `ingest_nifty50.py`: Variations for bulk processing.

### Maintenance & Gap Filling
- **yFinance fallbacks**: `backfill_eps.py`, `backfill_shares_yfinance.py`
- **Data Fixing Scripts**: `fix_maruti_cash.py`, `fix_tata_maruti.py`, `rescrape_nulls.py`
- **Scraping Utilities**: `scrape_book_value.py`, `scrape_promoter_stakes.py`, `trendlyne_scraper.py`
- **Database Utilities**: `setup_db.py`, `migrate_db.py`, `check_db_status.py`, `inspect_db.py`
- **MotherDuck Sync (Cloud DB)**: `sync_to_motherduck.py`, `patch_motherduck.py`, `push_financials_to_motherduck.py`

### Other Components
- `chat_sessions.py`, `user_context.py`: Handle LLM chat history and user context for the agentic interface.
- `chrome-extension/`: A browser extension component, intended for sentiment analysis via FinGPT or other models.
- `deploy_sector_hub.sh`, `server_update.sh`: Shell scripts for deployment and updates.
- `CLAUDE.md` / `DAILY_CONTEXT_LOG.md`: Developer context and logs for AI agents to maintain the project.

---

## 2. Databases

The project uses two primary DuckDB databases for local storage:

### `india_market.duckdb` (Fundamentals & Prices)
- **companies**: Company metadata (symbol, sector, industry, ISIN).
- **prices**: Daily stock prices (Bhavcopy + yfinance).
- **financials**: Annual and quarterly P&L, balance sheets, cash flows.
- **shareholding**: Promoter and institutional ownership percentages.
- **sector_benchmarks**: Median metrics across sectors (e.g. ROE median).

### `era_docs.duckdb` (Text & AI Embeddings)
- Used for RAG (Retrieval-Augmented Generation).
- Stores extracted text chunks from Annual Reports, Concalls, and Corporate Announcements.
- Contains OpenAI vector embeddings (`text-embedding-3-small`) to enable semantic search.

---

## 3. The Full Data Pipeline

### Phase A: Market Data & Fundamentals (The `india_market.py` Pipeline)
1. **Bootstrap**: Run `india_market.py` to create the initial tables. It pulls companies from NSE lists.
2. **Prices**: Fetches historical price data from NSE Bhavcopy archives. Gap-filling up to the current date is done via `yfinance` (`python india_market.py --fill-gap`).
3. **Financials**: Scrapes Screener.in for financials, balance sheets, and ratios. 
4. **Enrichment**: Computes valuation fields (e.g., `shares_outstanding`, `tax_expense`) and scrapes additional specific metrics via scripts like `scrape_book_value.py`.
5. **Benchmarking**: Computes sector medians (`--benchmarks` flag) for relative valuation across sectors.

### Phase B: Document Ingestion (The AI Pipeline)
1. **URL Discovery**: Scripts query NSE endpoints to find URLs for Annual Reports, Concalls, and Announcements.
2. **Downloading**: PDFs are downloaded locally (respecting NSE rate limits using semaphores).
3. **Extraction & Chunking**: `PyPDF` is used to extract text, which is then chunked into logical segments.
4. **Embedding**: Chunks are sent to OpenAI (`text-embedding-3-small`) to generate vector embeddings.
5. **Storage**: The text and vectors are saved to `era_docs.duckdb` using a single-threaded writer to prevent DuckDB concurrency issues. 
   *(Process executed via `batch_ingest.py`)*

### Phase C: Serving & Visualization
1. **Flask API**: `stock_server.py` loads read-only connections to DuckDB. It responds to frontend REST requests and serves in-memory cached data.
2. **Dashboard UI**: The user interacts with `stock_analyzer.html` and other views.
3. **LLM Chat (Agentic)**: Through `era_chat.html`, users can ask natural language questions. The backend retrieves contextual chunks from `era_docs.duckdb` via vector search and feeds them to an LLM to answer complex financial questions.

---

## 4. Operational Workflow & Maintenance
To keep the platform updated, a specific sequence is run:

1. **Daily Price Updates**:
   `python3 india_market.py --fill-gap`
2. **Annual Financial Refresh** (Post March earnings season):
   `python3 india_market.py --update-latest`
3. **Handling Missing Data**:
   Scripts like `india_market.py --enrich-gaps` and `india_market.py --fix-cash` fall back to yfinance or re-scrape to fill nulls.
4. **Cloud Sync**: 
   Optionally push data to MotherDuck or upload snapshots to S3 (via `batch_ingest.py`) for backup and cloud access.
