"""Smoke tests: every endpoint the frontend uses returns a sane response.

Each test hits a real HTTP endpoint against a uvicorn-served era-server.
We assert HTTP status is in the expected set and that the body parses as
JSON with the documented top-level shape. Endpoints that depend on
external services (Zerodha access token, Anthropic) are allowed to return
a documented error envelope instead of a 200, but must NOT 5xx.
"""
from __future__ import annotations

import pytest
import requests

pytestmark = pytest.mark.smoke

REQ_TIMEOUT = 15


# ── /health ──────────────────────────────────────────────────────────────────
def test_health_ok(base_url):
    r = requests.get(f"{base_url}/health", timeout=REQ_TIMEOUT)
    assert r.status_code == 200, r.text
    body = r.json()
    for key in ("status", "db_available", "db_live", "companies", "fin_records"):
        assert key in body, f"missing key {key} in /health"
    assert body["status"] == "ok"


# ── /api/symbols ─────────────────────────────────────────────────────────────
def test_symbols_list(base_url):
    r = requests.get(f"{base_url}/api/symbols", timeout=REQ_TIMEOUT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, list)
    assert len(body) > 0
    for entry in body[:3]:
        assert "symbol" in entry and "name" in entry


# ── /api/stock/{ticker} ─────────────────────────────────────────────────────
def test_stock_known_ticker(base_url, ticker_pool):
    sym = ticker_pool[0]
    r = requests.get(f"{base_url}/api/stock/{sym}", timeout=30)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("success") is not False, f"got error envelope: {body.get('error')}"
    for key in ("dates", "close", "annual_data"):
        assert key in body, f"missing key {key} in /api/stock/{sym}"


def test_stock_unknown_ticker_returns_error_envelope(base_url):
    r = requests.get(f"{base_url}/api/stock/XXNOTREAL", timeout=REQ_TIMEOUT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("success") is False
    assert "error" in body


# ── /api/quarterly/{ticker} ─────────────────────────────────────────────────
def test_quarterly(base_url, ticker_pool):
    r = requests.get(f"{base_url}/api/quarterly/{ticker_pool[0]}", timeout=REQ_TIMEOUT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("success") is True
    assert "quarterly" in body and isinstance(body["quarterly"], list)


# ── /api/sector-comparison/{ticker} ─────────────────────────────────────────
def test_sector_comparison(base_url, ticker_pool):
    r = requests.get(f"{base_url}/api/sector-comparison/{ticker_pool[0]}", timeout=30)
    assert r.status_code == 200, r.text
    body = r.json()
    # Either succeeds with peer data, or returns a documented error envelope.
    assert body.get("success") is not False or "error" in body


# ── /api/index-cmp/{ticker} ─────────────────────────────────────────────────
def test_index_cmp(base_url, ticker_pool):
    r = requests.get(f"{base_url}/api/index-cmp/{ticker_pool[0]}", timeout=REQ_TIMEOUT)
    # 200 if all index tables exist; 404 if missing; 500 with error envelope
    # if some tables exist but others don't (e.g. seed DB has index_prices
    # but not index_metadata). The latter still surfaces a JSON error.
    assert r.status_code in (200, 404, 500), r.text
    if r.status_code != 200:
        body = r.json()
        assert body.get("error") or body.get("success") is False


# ── /api/macro ──────────────────────────────────────────────────────────────
def test_macro_requires_metrics(base_url):
    r = requests.get(f"{base_url}/api/macro", timeout=REQ_TIMEOUT)
    assert r.status_code == 400
    assert "error" in r.json()


def test_macro_available(base_url):
    r = requests.get(f"{base_url}/api/macro/available", timeout=REQ_TIMEOUT)
    # 200 with list if macro_data exists; 404 if it doesn't.
    assert r.status_code in (200, 404), r.text


def test_macro_known_metric(base_url):
    r = requests.get(f"{base_url}/api/macro?metrics=nifty50", timeout=REQ_TIMEOUT)
    assert r.status_code in (200, 404), r.text
    if r.status_code == 200:
        body = r.json()
        for key in ("metrics", "units", "missing"):
            assert key in body


# ── /api/market/breadth + ey-spread ─────────────────────────────────────────
def test_market_breadth(base_url):
    r = requests.get(f"{base_url}/api/market/breadth", timeout=30)
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, dict)


def test_market_ey_spread(base_url):
    r = requests.get(f"{base_url}/api/market/ey-spread", timeout=30)
    assert r.status_code == 200, r.text


# ── /api/portfolio/* (Zerodha — gracefully degrade if not connected) ────────
def test_portfolio_status(base_url):
    r = requests.get(f"{base_url}/api/portfolio/status", timeout=REQ_TIMEOUT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "connected" in body or "status" in body or "error" in body


# ── /api/explore/query ──────────────────────────────────────────────────────
def test_explore_query_safe_select(base_url):
    r = requests.post(
        f"{base_url}/api/explore/query",
        json={"sql": "SELECT 1 AS one"},
        timeout=REQ_TIMEOUT,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "columns" in body and "rows" in body


def test_explore_query_rejects_write(base_url):
    r = requests.post(
        f"{base_url}/api/explore/query",
        json={"sql": "DELETE FROM companies"},
        timeout=REQ_TIMEOUT,
    )
    # Endpoint allow-lists SELECT/WITH/SHOW/DESCRIBE/PRAGMA and returns 403 otherwise.
    assert r.status_code in (400, 403), r.text
    assert "error" in r.json()
