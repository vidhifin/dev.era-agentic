"""Playwright e2e against the **Next.js app** (not the legacy stock_analyzer.html,
which was removed in the rebrand). Headless chromium.

Requires the Next frontend running and reachable at E2E_WEB_URL (default
http://localhost:3000), with its /api/* proxied to the backend (next.config.mjs
rewrites → BACKEND_URL). CI (test.yml) stands both up. If the frontend isn't
reachable, the whole module skips so the backend-only suite still passes locally.

Auth: the dashboard is gated by middleware.ts (checks the `era_session` cookie).
CI seeds a test user and mints a matching JWT into E2E_SESSION_JWT; we set it as
the cookie so the gated pages load and authed API calls (watchlist) don't 401.

Capped at ~5 tests on purpose — broad E2E gets high-maintenance fast.
"""
from __future__ import annotations

import os
import re

import pytest
import requests

pytestmark = pytest.mark.e2e

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    pytest.skip("playwright not installed", allow_module_level=True)

WEB_URL = os.environ.get("E2E_WEB_URL", "http://localhost:3000").rstrip("/")
SESSION_JWT = os.environ.get("E2E_SESSION_JWT", "")

# Skip the whole module unless the Next frontend is actually up.
try:
    requests.get(WEB_URL, timeout=5)
except Exception as e:  # noqa: BLE001
    pytest.skip(f"Next frontend not reachable at {WEB_URL} ({e})", allow_module_level=True)


def _session_cookie() -> dict:
    # httpOnly cookie set server-side via Playwright (JS can't). secure=False so
    # it rides over http in CI. Domain is derived from WEB_URL via `url`.
    return {
        "name": "era_session",
        "value": SESSION_JWT or "e2e-placeholder",
        "url": WEB_URL,
        "httpOnly": True,
        "sameSite": "Lax",
        "secure": False,
    }


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        yield b
        b.close()


@pytest.fixture
def anon_page(browser):
    """A page with no session cookie."""
    ctx = browser.new_context(base_url=WEB_URL)
    page = ctx.new_page()
    yield page
    ctx.close()


@pytest.fixture
def authed_page(browser):
    """A page carrying the seeded era_session cookie."""
    if not SESSION_JWT:
        pytest.skip("E2E_SESSION_JWT not set — cannot exercise gated dashboard")
    ctx = browser.new_context(base_url=WEB_URL)
    ctx.add_cookies([_session_cookie()])
    page = ctx.new_page()
    yield page
    ctx.close()


# ── Public surface ───────────────────────────────────────────────────────────

def test_landing_loads(anon_page):
    anon_page.goto(f"{WEB_URL}/", wait_until="domcontentloaded")
    anon_page.wait_for_load_state("networkidle", timeout=15000)
    # Landing links to the auth pages — a stable, content-agnostic signal it rendered.
    assert anon_page.locator("a[href='/login'], a[href='/signup']").count() > 0


def test_login_page_renders(anon_page):
    anon_page.goto(f"{WEB_URL}/login", wait_until="domcontentloaded")
    anon_page.wait_for_selector("input[type='password']", timeout=15000)
    assert anon_page.locator("input[type='password']").count() > 0


def test_dashboard_redirects_without_session(anon_page):
    anon_page.goto(f"{WEB_URL}/dashboard?ticker=RELIANCE", wait_until="domcontentloaded")
    # middleware.ts bounces unauthenticated users to /login?next=…
    anon_page.wait_for_url(re.compile(r"/login(\?|$)"), timeout=15000)
    assert "/login" in anon_page.url


# ── Gated dashboard ──────────────────────────────────────────────────────────

def test_dashboard_renders_for_ticker(authed_page):
    authed_page.goto(f"{WEB_URL}/dashboard?ticker=RELIANCE", wait_until="domcontentloaded")
    # StockHeader renders the ticker as an <h1>; seed DB has RELIANCE.
    authed_page.wait_for_selector("h1:has-text('RELIANCE')", timeout=25000)
    assert authed_page.locator("h1:has-text('RELIANCE')").first.is_visible()
    # Price block renders a ₹ figure once /api/stock/RELIANCE resolves.
    authed_page.wait_for_selector("text=/₹\\s*[0-9]/", timeout=25000)


def test_dashboard_section_nav_present(authed_page):
    authed_page.goto(f"{WEB_URL}/dashboard?ticker=RELIANCE", wait_until="domcontentloaded")
    authed_page.wait_for_selector("h1:has-text('RELIANCE')", timeout=25000)
    # Scroll-spy section nav includes an "Overview" entry.
    assert authed_page.get_by_text("Overview", exact=False).count() > 0
