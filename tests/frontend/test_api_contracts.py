"""API contracts: ensure responses match what stock_analyzer.html consumes.

This catches silent backend changes that would break the UI without any
backend test failing — e.g. a renamed key in the JSON shape.
"""
from __future__ import annotations

import pytest
import requests

REQ_TIMEOUT = 30


def _get_json(base_url, path):
    r = requests.get(f"{base_url}{path}", timeout=REQ_TIMEOUT)
    assert r.status_code == 200, f"{path}: HTTP {r.status_code} — {r.text[:200]}"
    return r.json()


def test_symbols_shape(base_url):
    """Dashboard expects [{symbol, name}, ...] for the autocomplete dropdown."""
    body = _get_json(base_url, "/api/symbols")
    assert isinstance(body, list) and body
    for entry in body[:5]:
        assert set(entry.keys()) >= {"symbol", "name"}


def test_stock_shape(base_url, ticker_pool):
    """Dashboard reads dates/close for the price chart and annual_data for EPS bars."""
    body = _get_json(base_url, f"/api/stock/{ticker_pool[0]}")
    for key in ("dates", "open", "high", "low", "close", "volume", "adjclose", "annual_data"):
        assert key in body, f"/api/stock missing key {key}"
    assert len(body["dates"]) == len(body["close"])
    if body["annual_data"]:
        row = body["annual_data"][0]
        for key in ("year", "eps", "revenue", "fy_date"):
            assert key in row, f"annual_data row missing {key}"


def test_quarterly_shape(base_url, ticker_pool):
    body = _get_json(base_url, f"/api/quarterly/{ticker_pool[0]}")
    assert body.get("success") is True
    assert "quarterly" in body
    if body["quarterly"]:
        row = body["quarterly"][0]
        for key in ("year", "quarter", "label", "revenue", "net_profit", "eps"):
            assert key in row, f"quarterly row missing {key}"


def test_market_breadth_shape(base_url):
    """Signals tab reads current.total/above/pct_above for the gauge,
    and history[] for the monthly trend chart."""
    body = _get_json(base_url, "/api/market/breadth")
    assert "current" in body and "history" in body
    cur = body["current"]
    for key in ("total", "above", "pct_above"):
        assert key in cur, f"/api/market/breadth current missing {key}"
    assert isinstance(body["history"], list)


def test_portfolio_status_shape(base_url):
    """Dashboard checks connected/status before showing the Connect button."""
    r = requests.get(f"{base_url}/api/portfolio/status", timeout=REQ_TIMEOUT)
    assert r.status_code == 200
    body = r.json()
    # At least one of these must be present so the UI can decide what to render.
    assert any(k in body for k in ("connected", "status", "error"))
