"""Smoke test for the data-quality layer (data_quality.py).

Runs the full check battery against the seed DB and asserts it completes and
emits flags. Exit code 0/2/3 are all "ran fine" (clean / warnings / errors) —
the seed is tiny so warnings are expected; we only fail on a crash.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DQ_SCRIPT = REPO / "data_quality.py"
SEED = REPO / "tests" / "fixtures" / "seed.duckdb"


@pytest.mark.skipif(not (DQ_SCRIPT.exists() and SEED.exists()),
                    reason="data_quality.py or seed.duckdb missing")
def test_data_quality_runs_against_seed():
    import duckdb
    con = duckdb.connect(str(SEED), read_only=True)
    latest = con.execute("SELECT MAX(date) FROM prices").fetchone()[0]
    con.close()

    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run(
            [sys.executable, str(DQ_SCRIPT), "--db", str(SEED),
             "--dq-db", os.path.join(d, "dq.duckdb"), "--json",
             "--today", str(latest)],
            capture_output=True, text=True, timeout=120,
        )
    assert r.returncode in (0, 2, 3), f"DQ crashed (exit {r.returncode}): {r.stderr[-800:]}"
    out = json.loads(r.stdout)
    assert "flags" in out
    # null-rate checks always emit (one per tracked field) — proves the battery ran.
    assert any(f["check"] == "null_rate" for f in out["flags"]), out
