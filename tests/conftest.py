"""Shared fixtures: live_server URL, ticker pool, prod URL.

The runner script (tests/run_tests.sh) and CI both start uvicorn separately
and wait for /health to respond before invoking pytest. Tests just read
LIVE_SERVER_URL from env (default http://localhost:5050).
"""
from __future__ import annotations

import os
import pytest
import requests


@pytest.fixture(scope="session")
def base_url() -> str:
    return os.environ.get("LIVE_SERVER_URL", "http://localhost:5050").rstrip("/")


@pytest.fixture(scope="session")
def prod_url() -> str:
    return os.environ.get("PROD_URL", "https://era.fintervue.com").rstrip("/")


@pytest.fixture(scope="session")
def ticker_pool() -> list[str]:
    raw = os.environ.get("TEST_TICKERS", "RELIANCE,INFY,TCS,HDFCBANK,ITC")
    return [t.strip().upper() for t in raw.split(",") if t.strip()]


@pytest.fixture(scope="session", autouse=True)
def _assert_server_alive(base_url):
    """Skip the whole session early if the local server isn't up."""
    try:
        r = requests.get(f"{base_url}/health", timeout=5)
        if r.status_code != 200:
            pytest.skip(f"Server at {base_url} returned {r.status_code}, skipping suite")
    except Exception as e:
        pytest.skip(f"Server at {base_url} not reachable ({e}); start it before running tests")


def pytest_collection_modifyitems(config, items):
    """Skip @pytest.mark.prod tests unless TEST_PROD=1."""
    if os.environ.get("TEST_PROD") == "1":
        return
    skip_prod = pytest.mark.skip(reason="prod tests gated by TEST_PROD=1")
    for item in items:
        if "prod" in item.keywords:
            item.add_marker(skip_prod)
