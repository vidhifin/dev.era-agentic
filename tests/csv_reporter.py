"""pytest plugin: writes per-run CSV to test-results/<UTC-timestamp>.csv.

Columns: timestamp, suite, test_name, status, duration_ms, error
"""
from __future__ import annotations

import csv
import datetime
import os
from pathlib import Path

_RESULTS: list[dict] = []
_RUN_TS = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H-%M-%SZ")


def _suite_of(nodeid: str) -> str:
    parts = nodeid.split("/")
    if "backend" in parts:
        return "backend"
    if "frontend" in parts:
        return "frontend"
    return "other"


def _short_error(longrepr) -> str:
    if longrepr is None:
        return ""
    text = str(longrepr).strip().splitlines()
    first = text[0] if text else ""
    return first.replace('"', "'")[:200]


def pytest_runtest_logreport(report):
    if report.when != "call" and not (report.when == "setup" and report.outcome == "failed"):
        return
    _RESULTS.append({
        "timestamp": _RUN_TS,
        "suite":     _suite_of(report.nodeid),
        "test_name": report.nodeid,
        "status":    report.outcome,
        "duration_ms": int(report.duration * 1000),
        "error":     _short_error(report.longrepr) if report.outcome != "passed" else "",
    })


def pytest_sessionfinish(session, exitstatus):
    out_dir = Path(os.environ.get("TEST_RESULTS_DIR", "test-results"))
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{_RUN_TS}.csv"
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=["timestamp", "suite", "test_name", "status", "duration_ms", "error"]
        )
        writer.writeheader()
        writer.writerows(_RESULTS)
    print(f"\n[csv_reporter] wrote {out_path} ({len(_RESULTS)} rows)")
