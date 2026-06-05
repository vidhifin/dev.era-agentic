"""Postgres data layer for ERA-agentic transactional/app data.

App/transactional data (auth, chat, profiles, waitlist, broker, feedback,
analytics, recommendations, NSE calendar, macro) lives in Postgres via
SQLAlchemy 2.0 + Alembic. Analytical market data (india_market.duckdb,
in_guidance.duckdb) and RAG (era_docs.duckdb) remain on DuckDB and are
accessed through db_connection.py — NOT through this package.
"""
