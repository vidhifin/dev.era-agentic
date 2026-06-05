"""Data sanity: known good tickers return non-degenerate data.

These run against a real DB (local india_market.duckdb, or the seed fixture
in CI). They check that the data the dashboard depends on actually exists —
not just that the endpoint is up.
"""
from __future__ import annotations

import datetime
import os

import pytest
import requests

pytestmark = pytest.mark.sanity

REQ_TIMEOUT = 30


def test_health_has_data(base_url):
    body = requests.get(f"{base_url}/health", timeout=REQ_TIMEOUT).json()
    assert body.get("companies", 0) > 0, "companies table is empty"
    assert body.get("fin_records", 0) > 0, "financials table is empty"


def test_stock_has_prices_and_financials(base_url, ticker_pool):
    failures = []
    for sym in ticker_pool:
        body = requests.get(f"{base_url}/api/stock/{sym}", timeout=REQ_TIMEOUT).json()
        if body.get("success") is False:
            failures.append(f"{sym}: error envelope ({body.get('error')})")
            continue
        closes = body.get("close") or []
        if len(closes) < 100:
            failures.append(f"{sym}: <100 price rows ({len(closes)})")
            continue
        if not body.get("annual_data"):
            failures.append(f"{sym}: no annual_data")
            continue
        last_close = next((c for c in reversed(closes) if c), None)
        if not last_close or last_close <= 0:
            failures.append(f"{sym}: last close not positive ({last_close})")
    assert not failures, "; ".join(failures)


def test_stock_has_recent_prices(base_url, ticker_pool):
    """Latest price should be within 30 days. Skip on weekends rather than fail.

    30d (not 14d) accommodates the user's periodic gap-fill cadence — prices
    sit a few weeks stale until --fill-gap runs. CI seed DB is exempt: it's
    a frozen snapshot, so set TEST_SKIP_FRESHNESS=1 there.
    """
    if os.environ.get("TEST_SKIP_FRESHNESS") == "1":
        pytest.skip("freshness check disabled (TEST_SKIP_FRESHNESS=1)")
    today = datetime.date.today()
    if today.weekday() >= 5:
        pytest.skip("weekend — markets closed; skipping freshness check")
    stale = []
    for sym in ticker_pool:
        body = requests.get(f"{base_url}/api/stock/{sym}", timeout=REQ_TIMEOUT).json()
        dates = body.get("dates") or []
        if not dates:
            continue
        latest = datetime.date.fromisoformat(dates[-1])
        if (today - latest).days > 30:
            stale.append(f"{sym}: latest={latest}, {(today - latest).days}d old")
    assert not stale, "; ".join(stale)


def test_stock_eps_populated(base_url, ticker_pool):
    """Latest annual EPS should not be null for blue chips."""
    missing = []
    for sym in ticker_pool:
        body = requests.get(f"{base_url}/api/stock/{sym}", timeout=REQ_TIMEOUT).json()
        annual = body.get("annual_data") or []
        if not annual:
            missing.append(f"{sym}: no annual rows")
            continue
        latest = annual[-1]
        if latest.get("eps") is None:
            missing.append(f"{sym}: latest year {latest.get('year')} EPS is null")
    assert not missing, "; ".join(missing)


def test_quarterly_has_recent_rows(base_url, ticker_pool):
    empty = []
    for sym in ticker_pool:
        body = requests.get(f"{base_url}/api/quarterly/{sym}", timeout=REQ_TIMEOUT).json()
        if not body.get("quarterly"):
            empty.append(sym)
    assert not empty, f"no quarterly data for: {empty}"


def test_symbols_count_is_reasonable(base_url):
    body = requests.get(f"{base_url}/api/symbols", timeout=REQ_TIMEOUT).json()
    # Local DB has ~2,300; seed DB has ~5. Either is fine — just not zero.
    assert len(body) >= 5, f"only {len(body)} symbols returned"
