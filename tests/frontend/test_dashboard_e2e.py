"""Playwright dashboard smoke. Headless chromium.

Capped at ~5 tests on purpose — broader E2E becomes high-maintenance fast.
"""
from __future__ import annotations

import os
import pytest

pytestmark = pytest.mark.e2e

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    pytest.skip("playwright not installed", allow_module_level=True)


@pytest.fixture(scope="module")
def browser_context(base_url):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(base_url=base_url)
        yield ctx
        ctx.close()
        browser.close()


def test_dashboard_loads_without_console_errors(browser_context, base_url):
    page = browser_context.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.goto(f"{base_url}/", wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle", timeout=15000)
    # Filter known-benign noise (favicon, third-party tracker blocks)
    real = [e for e in errors if "favicon" not in e.lower() and "net::err_blocked" not in e.lower()]
    assert not real, f"console errors: {real[:3]}"


def test_ticker_input_present(browser_context, base_url):
    page = browser_context.new_page()
    page.goto(f"{base_url}/", wait_until="domcontentloaded")
    # Either #ticker or #in-page-q must be present (in-page search uses one of them)
    assert page.locator("#ticker, #in-page-q").count() > 0


def test_ticker_query_param_triggers_chart(browser_context, base_url, ticker_pool):
    sym = ticker_pool[0]
    page = browser_context.new_page()
    page.goto(f"{base_url}/?ticker={sym}", wait_until="domcontentloaded")
    # Wait up to 20s for the Plotly chart to mount inside #chart
    page.wait_for_selector("#chart", timeout=20000)
    # Plotly creates an SVG container once the chart renders
    page.wait_for_function(
        "() => document.querySelector('#chart') && document.querySelector('#chart').children.length > 0",
        timeout=20000,
    )


def test_nav_tabs_switch(browser_context, base_url, ticker_pool):
    page = browser_context.new_page()
    page.goto(f"{base_url}/?ticker={ticker_pool[0]}", wait_until="domcontentloaded")
    page.wait_for_selector("#nav-valuation", timeout=15000)
    page.click("#nav-valuation")
    # Page shouldn't crash; #val-results (or its container) becomes visible.
    page.wait_for_selector("#val-results", state="attached", timeout=10000)


def test_era_chat_tab_input_visible(browser_context, base_url, ticker_pool):
    page = browser_context.new_page()
    page.goto(f"{base_url}/?ticker={ticker_pool[0]}", wait_until="domcontentloaded")
    if page.locator("#btab-era").count() == 0:
        pytest.skip("ERA chat tab not in this build")
    page.click("#btab-era")
    page.wait_for_selector("#era-input", state="attached", timeout=10000)
