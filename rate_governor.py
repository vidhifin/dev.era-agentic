#!/usr/bin/env python3
"""Distributed per-source rate governor (token bucket in shared Postgres).

Caps the AGGREGATE request rate to each source (NSE / BSE / Screener / …) no matter
how many fetchers or IPs are running — on-box threads AND, later, many Lambdas.
This is how we **distribute the work without evading the source's limit**: every
fetch must `acquire()` a token first, and all callers share ONE token bucket row in
RDS, so the combined request rate stays under the configured limit.

Raising a limit (e.g. an official/paid feed) is a CONFIG change — set ERA_RATE_LIMITS
(JSON) or edit the defaults — the pipeline is unchanged.

Backing store: the shared cache Postgres (db.engine.get_cache_engine), reachable by
both the EC2 box and Lambda. Table `rate_buckets(source PK, tokens, rate, burst,
updated_at)`; refill+decrement is atomic via SELECT … FOR UPDATE on the row.
"""
from __future__ import annotations

import json
import os
import time

from sqlalchemy import text

# req/s + burst per source. Conservative/polite defaults; override with the
# ERA_RATE_LIMITS env var (JSON), e.g. '{"bse": {"rate": 4, "burst": 8}}'.
_DEFAULT_LIMITS = {
    "nse":      {"rate": 3.0, "burst": 6.0},
    "bse":      {"rate": 1.0, "burst": 3.0},
    "screener": {"rate": 0.8, "burst": 2.0},
    "default":  {"rate": 2.0, "burst": 4.0},
}


def _load_limits() -> dict:
    raw = os.getenv("ERA_RATE_LIMITS", "").strip()
    if raw:
        try:
            return {**_DEFAULT_LIMITS, **json.loads(raw)}
        except Exception:  # noqa: BLE001 — bad override → fall back to defaults
            pass
    return _DEFAULT_LIMITS


def _default_engine():
    """Lazily resolve the shared cache Postgres engine (era_prod)."""
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.join(here, "era-server"))
    from db.engine import get_cache_engine  # type: ignore
    return get_cache_engine()


class RateGovernor:
    """Token-bucket rate limiter shared across processes/hosts via Postgres."""

    def __init__(self, engine=None, limits: dict | None = None):
        self._engine = engine
        self._limits = limits or _load_limits()

    @property
    def engine(self):
        if self._engine is None:
            self._engine = _default_engine()
        return self._engine

    def _cfg(self, source: str) -> dict:
        return (self._limits.get(source)
                or self._limits.get("default")
                or {"rate": 2.0, "burst": 4.0})

    def ensure(self, source: str) -> None:
        """Create/refresh the bucket row for `source` with its configured rate/burst."""
        c = self._cfg(source)
        with self.engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO rate_buckets (source, tokens, rate, burst, updated_at)
                VALUES (:s, :burst, :rate, :burst, now())
                ON CONFLICT (source) DO UPDATE SET rate = :rate, burst = :burst
            """), {"s": source, "rate": c["rate"], "burst": c["burst"]})

    def acquire(self, source: str, *, timeout: float = 300.0) -> bool:
        """Block until a token is available for `source`, or return False after
        `timeout`. Refill (rate × elapsed, capped at burst) + decrement is atomic
        per row (SELECT … FOR UPDATE); the sleep happens OUTSIDE the txn so the row
        lock isn't held while waiting."""
        self.ensure(source)
        deadline = time.monotonic() + timeout
        while True:
            with self.engine.begin() as conn:
                row = conn.execute(text("""
                    SELECT tokens, rate, burst,
                           EXTRACT(EPOCH FROM (now() - updated_at)) AS elapsed
                    FROM rate_buckets WHERE source = :s FOR UPDATE
                """), {"s": source}).first()
                rate = float(row.rate) or 0.0
                tokens = min(float(row.burst), float(row.tokens) + rate * float(row.elapsed))
                if tokens >= 1.0:
                    conn.execute(text(
                        "UPDATE rate_buckets SET tokens = :t, updated_at = now() WHERE source = :s"),
                        {"t": tokens - 1.0, "s": source})
                    return True
                # credit the refill so far; compute how long until 1 token accrues
                conn.execute(text(
                    "UPDATE rate_buckets SET tokens = :t, updated_at = now() WHERE source = :s"),
                    {"t": tokens, "s": source})
                wait = (1.0 - tokens) / rate if rate > 0 else 1.0
            if time.monotonic() + wait > deadline:
                return False
            time.sleep(min(wait, 1.0))
