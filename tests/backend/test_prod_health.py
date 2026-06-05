"""Production probe — gated by TEST_PROD=1.

Thin sanity check against the deployed era.fintervue.com. Not run in PR CI;
intended for post-deploy verification or manual `--include-prod` runs.
"""
from __future__ import annotations

import pytest
import requests

pytestmark = pytest.mark.prod

REQ_TIMEOUT = 15


def test_prod_health(prod_url):
    r = requests.get(f"{prod_url}/health", timeout=REQ_TIMEOUT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("status") == "ok"


def test_prod_symbols(prod_url):
    r = requests.get(f"{prod_url}/api/symbols", timeout=REQ_TIMEOUT)
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list) and len(body) >= 1000, (
        f"prod /api/symbols returned only {len(body)} entries"
    )
