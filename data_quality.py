#!/usr/bin/env python3
"""ERA data-quality layer — validate india_market.duckdb after each refresh and
flag missing / stale / wrong data.

WHY: the daily price feed is single-source (yfinance, NSE `.NS` + BSE `.BO`) and
financials are a Screener scrape — both fail silently (a stale feed, a scraper
regression that nulls a column, a bad tick). Nothing detected that before this.

WHAT IT DOES: runs a battery of read-only checks against india_market.duckdb,
emits FLAGS with a severity (ERROR / WARN / INFO), writes them to a SEPARATE
data_quality.duckdb (so it never needs the write lock on the analytics DB and
can run while the API is up), prints a human report, and sets an exit code:
  0 = clean, 2 = warnings only, 3 = at least one ERROR.

Null-rate regression is detected by comparing each field's current null-rate to
the previous run stored in data_quality.duckdb (first run just seeds a baseline).

USAGE:
  python3 data_quality.py                          # default DB paths, human report
  python3 data_quality.py --db PATH --dq-db PATH    # explicit
  python3 data_quality.py --json                    # machine-readable summary
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb


def _load_env() -> None:
    """Load .env from the same levels main.py does (era-server/, repo root, $HOME)
    so standalone/cron runs see DATABASE_URL_*, RESEND_API_KEY, ERA_ALERT_* etc.
    (DB URLs + Resend key live in the repo-root .env, not era-server/.env.)"""
    try:
        from dotenv import load_dotenv
    except Exception:  # noqa: BLE001
        return
    here = Path(__file__).resolve().parent
    for p in (here / "era-server" / ".env", here / ".env", Path.home() / ".env"):
        try:
            if p.exists():
                load_dotenv(p, override=False)
        except Exception:  # noqa: BLE001
            pass


def _issue_key(check: str, scope: str, symbol: str | None) -> str:
    """Stable key so an issue is tracked across runs (and resolved when gone)."""
    raw = f"{check}|{scope}|{symbol or ''}"
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def sync_to_postgres(flags: list[dict], run_ts: datetime, trigger: str) -> dict | None:
    """Reconcile ERROR/WARN flags into the shared-cache Postgres dq_issues table:
    present-now → open (refresh), previously-open & gone → resolved (timestamp).
    Records the run in dq_runs. Graceful no-op if Postgres/era-server isn't
    reachable (so the script still works standalone / in CI without PG).
    Returns a summary dict, or None if the sync was skipped.
    """
    try:
        _era = Path(__file__).resolve().parent / "era-server"
        sys.path.insert(0, str(_era))
        _load_env()   # ensure DATABASE_URL_PROD etc. are present for the cache engine
        from db.engine import CacheSessionLocal       # type: ignore
        from db.models import DqIssue, DqRun           # type: ignore
    except Exception as e:  # noqa: BLE001
        print(f"[dq] Postgres sync skipped (import): {e}", file=sys.stderr, flush=True)
        return None

    tracked = [f for f in flags if f["severity"] in ("ERROR", "WARN")]
    errors = sum(1 for f in flags if f["severity"] == "ERROR")
    warns = sum(1 for f in flags if f["severity"] == "WARN")
    try:
        with CacheSessionLocal() as s:
            present_keys = set()
            for f in tracked:
                key = _issue_key(f["check"], f["scope"], f.get("symbol"))
                present_keys.add(key)
                row = s.get(DqIssue, key)
                if row is None:
                    s.add(DqIssue(
                        issue_key=key, check_name=f["check"], severity=f["severity"],
                        scope=f["scope"], symbol=f.get("symbol"), detail=f["detail"],
                        value=f.get("value"), status="open",
                        first_seen=run_ts, last_seen=run_ts, resolved_at=None))
                else:
                    row.severity = f["severity"]; row.detail = f["detail"]
                    row.value = f.get("value"); row.last_seen = run_ts
                    row.status = "open"; row.resolved_at = None
            # Resolve issues that were open but no longer appear.
            resolved = 0
            for row in s.query(DqIssue).filter(DqIssue.status == "open").all():
                if row.issue_key not in present_keys:
                    row.status = "resolved"; row.resolved_at = run_ts
                    resolved += 1
            s.add(DqRun(run_ts=run_ts, trigger=trigger, total=len(flags),
                        errors=errors, warns=warns, resolved=resolved))
            s.commit()
        print(f"[dq] Postgres sync OK: {len(tracked)} open, {resolved} resolved", file=sys.stderr, flush=True)
        return {"open": len(tracked), "resolved": resolved, "errors": errors, "warns": warns}
    except Exception as e:  # noqa: BLE001
        print(f"[dq] Postgres sync failed: {e}", file=sys.stderr, flush=True)
        return None

# Fields whose null-rate we track for scraper-regression detection (latest FY).
TRACKED_FIN_FIELDS = [
    "revenue", "net_profit", "eps", "operating_cash_flow",
    "cash_equivalents", "shares_outstanding", "profit_before_tax",
]
NULL_RATE_JUMP_WARN = 5.0    # percentage points
NULL_RATE_JUMP_ERROR = 15.0
PRICE_FRESH_WARN_DAYS = 2
PRICE_FRESH_ERROR_DAYS = 4
OUTLIER_PCT = 50.0           # |day-over-day %| above this → review (often a split)
SHAREHOLDING_OVER_TOL = 1.0  # flag only if the 4 buckets sum to >100 (impossible)
PROMOTER_MAX_PCT = 75.0      # SEBI min public shareholding 25% → promoter ≤ 75%
BS_IDENTITY_TOL = 0.05       # |equity − (equity_capital+reserves)| / equity
# Effective tax rate = (PBT − PAT) / PBT. Negative tax (credits/DTA) is NORMAL,
# so we DON'T flag PAT>PBT per se — only an implausible rate (likely a data error
# or a swapped/mis-scraped line). Wide band to avoid penalising real one-offs.
TAX_RATE_MIN = -0.60
TAX_RATE_MAX = 0.65
TAX_MATERIAL_PBT_CR = 50.0   # ignore tiny-PBT cos (small base → huge % artefacts)

# ── Per-stock completeness (data-correctness program, P0) ──
COMPLETENESS_FIN_FLOOR_FY = 2015     # Screener history floor; don't expect earlier FYs
COMPLETENESS_DEAD_DAYS    = 400      # last price older ⇒ delisted/dead ⇒ stop expecting after that FY
COMPLETENESS_FY_LAG       = 1        # don't penalise the just-ended (often-unpublished) FY
COMPLETENESS_REQUIRED = [            # core annual fields expected per active FY
    "revenue", "net_profit", "eps", "assets", "liabilities", "equity", "debt",
    "operating_cash_flow", "cash_equivalents", "shares_outstanding", "profit_before_tax"]
COMPLETENESS_ZERO_IMPLAUSIBLE = {"revenue", "assets", "equity", "shares_outstanding"}  # 0 also = absent
COMPLETENESS_MISSING_CAP = 50        # cap the stored missing-items list (count kept truthfully)


def _fy_of(d: date) -> int:
    """Indian fiscal year (ending March) that `d` falls in."""
    return d.year if d.month >= 4 else d.year - 1


def _to_date(v):
    """Coerce a DuckDB date/datetime/ISO-string to a date (or None)."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
    except Exception:
        return None


class DQ:
    def __init__(self, con: duckdb.DuckDBPyConnection, today: date):
        self.con = con
        self.today = today
        self.flags: list[dict] = []

    def flag(self, check: str, severity: str, detail: str, scope: str = "db",
             symbol: str | None = None, value: float | None = None) -> None:
        self.flags.append({
            "check": check, "severity": severity, "scope": scope,
            "symbol": symbol, "detail": detail, "value": value,
        })

    def _q(self, sql: str, params: list | None = None):
        return self.con.execute(sql, params or []).fetchall()

    # ── checks ────────────────────────────────────────────────────────────
    def check_price_freshness(self):
        latest = self._q("SELECT MAX(date) FROM prices")[0][0]
        if latest is None:
            self.flag("price_freshness", "ERROR", "prices table is empty")
            return
        days = (self.today - latest).days
        sev = ("ERROR" if days > PRICE_FRESH_ERROR_DAYS
               else "WARN" if days > PRICE_FRESH_WARN_DAYS else "INFO")
        self.flag("price_freshness", sev,
                  f"latest price date {latest} is {days} day(s) old", value=days)

    def check_recent_price_coverage(self):
        cutoff = self.today - timedelta(days=7)
        for ex, in self._q("SELECT DISTINCT exchange FROM companies WHERE exchange IS NOT NULL"):
            total = self._q("SELECT COUNT(*) FROM companies WHERE exchange=?", [ex])[0][0]
            covered = self._q(
                "SELECT COUNT(DISTINCT c.symbol) FROM companies c "
                "JOIN prices p ON p.symbol=c.symbol AND p.date>=? WHERE c.exchange=?",
                [cutoff, ex])[0][0]
            pct = 100.0 * covered / total if total else 0.0
            sev = "WARN" if pct < 60 else "INFO"
            self.flag("price_coverage", sev,
                      f"{ex}: {covered}/{total} companies ({pct:.0f}%) have a price in the last 7d",
                      scope=ex, value=round(pct, 1))

    def check_nonpositive_prices(self):
        cutoff = self.today - timedelta(days=7)
        bad = self._q(
            "SELECT symbol, date, close FROM prices "
            "WHERE date>=? AND (close IS NULL OR close<=0) ORDER BY date DESC LIMIT 50", [cutoff])
        if bad:
            for sym, d, cl in bad[:10]:
                self.flag("nonpositive_price", "ERROR",
                          f"close={cl} on {d}", scope="symbol", symbol=sym)
            if len(bad) > 10:
                self.flag("nonpositive_price", "ERROR",
                          f"...and {len(bad)-10} more recent non-positive closes")

    def check_price_outliers(self):
        # Day-over-day move on the latest date per symbol; |%|>OUTLIER_PCT → review.
        # Only symbols in `companies` (orphan/delisted price-only symbols are
        # excluded — see check_orphan_symbols). A move that coincides with a known
        # split/bonus (corporate_actions) is suppressed (expected on unadjusted data).
        rows = self._q(
            """
            WITH latest AS (SELECT MAX(date) d FROM prices),
            two AS (
              SELECT symbol, date, close,
                     ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) rn
              FROM prices WHERE date <= (SELECT d FROM latest)
            )
            SELECT a.symbol, a.date, a.close, b.close
            FROM two a JOIN two b ON a.symbol=b.symbol AND a.rn=1 AND b.rn=2
            JOIN companies c ON c.symbol = a.symbol
            WHERE b.close IS NOT NULL AND b.close>0 AND a.close IS NOT NULL
              AND abs(a.close/b.close - 1.0)*100 > ?
            ORDER BY abs(a.close/b.close - 1.0) DESC LIMIT 40
            """, [OUTLIER_PCT])
        shown = 0
        for sym, dt, cur, prev in rows:
            if shown >= 15:
                break
            # Suppress if a split/bonus is recorded near this date (expected drop).
            ca = self._q(
                "SELECT count(*) FROM corporate_actions WHERE symbol=? "
                "AND action_type IN ('split','bonus') "
                "AND abs(date_diff('day', date, ?)) <= 7", [sym, dt])
            if ca and ca[0][0]:
                continue
            pct = (cur / prev - 1.0) * 100
            self.flag("price_outlier", "WARN",
                      f"{prev:.2f} → {cur:.2f} ({pct:+.0f}%) — verify (bad tick? no split/bonus on record)",
                      scope="symbol", symbol=sym, value=round(pct, 1))
            shown += 1

    def check_orphan_symbols(self):
        # Symbols with recent prices but no `companies` row (delisted/renamed).
        # Reported so they're visible for cleanup; excluded from the price checks.
        cutoff = self.today - timedelta(days=7)
        rows = self._q(
            "SELECT DISTINCT p.symbol FROM prices p "
            "LEFT JOIN companies c ON c.symbol=p.symbol "
            "WHERE p.date>=? AND c.symbol IS NULL", [cutoff])
        if rows:
            self.flag("orphan_symbols", "INFO",
                      f"{len(rows)} symbols have recent prices but no company record "
                      f"(delisted/renamed — excluded from price checks); "
                      f"e.g. {', '.join(r[0] for r in rows[:8])}", value=len(rows))

    def check_financials_null_rates(self, dq):
        fy = _fy_of(self.today)
        base = self._q(
            "SELECT COUNT(*) FROM financials WHERE quarter=0 AND year>=?", [fy - 10])[0][0]
        if not base:
            self.flag("null_rate", "INFO", "no recent annual rows to rate")
            return
        prev = dq.prev_null_rates()
        for f in TRACKED_FIN_FIELDS:
            nulls = self._q(
                f"SELECT COUNT(*) FROM financials WHERE quarter=0 AND year>=? AND {f} IS NULL",
                [fy - 10])[0][0]
            rate = 100.0 * nulls / base
            dq.record_null_rate(f, rate)
            p = prev.get(f)
            if p is None:
                self.flag("null_rate", "INFO", f"{f}: {rate:.1f}% null (baseline seeded)",
                          scope="field", value=round(rate, 1))
            else:
                jump = rate - p
                sev = ("ERROR" if jump > NULL_RATE_JUMP_ERROR
                       else "WARN" if jump > NULL_RATE_JUMP_WARN else "INFO")
                msg = (f"{f}: {rate:.1f}% null (was {p:.1f}%, "
                       f"{'+' if jump>=0 else ''}{jump:.1f}pp)")
                self.flag("null_rate", sev, msg, scope="field", value=round(rate, 1))

    def check_stale_financials(self):
        fy = _fy_of(self.today)
        # Companies that have prices (likely active) but whose latest annual year is old.
        rows = self._q(
            """
            SELECT c.symbol, MAX(f.year) my
            FROM companies c
            JOIN financials f ON f.symbol=c.symbol AND f.quarter=0
            WHERE c.symbol IN (SELECT DISTINCT symbol FROM prices WHERE date>=?)
            GROUP BY c.symbol HAVING MAX(f.year) < ?
            """, [self.today - timedelta(days=400), fy - 1])
        if rows:
            self.flag("stale_financials", "WARN",
                      f"{len(rows)} actively-priced companies have no annual data for FY{fy-1} "
                      f"(latest < {fy-1}); e.g. {', '.join(r[0] for r in rows[:8])}",
                      value=len(rows))

    def check_shareholding_sums(self):
        rows = self._q(
            """
            WITH latest AS (
              SELECT symbol, MAX(quarter_end) qe FROM shareholding GROUP BY symbol)
            SELECT s.symbol, s.promoter_pct, s.fii_pct, s.dii_pct, s.public_pct
            FROM shareholding s JOIN latest l ON s.symbol=l.symbol AND s.quarter_end=l.qe
            WHERE s.promoter_pct IS NOT NULL AND s.public_pct IS NOT NULL
            """)
        # We only store promoter/FII/DII/public; Government/Others buckets aren't
        # captured, so sum<100 is EXPECTED (the residual is uncaptured holders) and
        # NOT flagged. We flag: (a) sum>100 — impossible, a real over-count/error;
        # (b) promoter>75% — SEBI minimum-public-shareholding (≥25%) check / verify.
        # (FII/DII caps are sector-specific and not enforced here.)
        over, mps = [], []
        for sym, pr, fii, dii, pub in rows:
            tot = sum(x or 0 for x in (pr, fii, dii, pub))
            if tot > 100.0 + SHAREHOLDING_OVER_TOL:
                over.append((sym, tot))
            if pr is not None and pr > PROMOTER_MAX_PCT:
                mps.append((sym, pr))
        for sym, tot in sorted(over, key=lambda x: -x[1])[:10]:
            self.flag("shareholding_sum", "WARN",
                      f"holdings sum to {tot:.1f}% (>100 — over-counted, data error)",
                      scope="symbol", symbol=sym, value=round(tot, 1))
        for sym, pr in sorted(mps, key=lambda x: -x[1])[:10]:
            self.flag("shareholding_mps", "WARN",
                      f"promoter {pr:.1f}% > {PROMOTER_MAX_PCT:.0f}% (public <25% — MPS/verify)",
                      scope="symbol", symbol=sym, value=round(pr, 1))
        if len(mps) > 10:
            self.flag("shareholding_mps", "INFO",
                      f"{len(mps)} companies with promoter > {PROMOTER_MAX_PCT:.0f}%", value=len(mps))

    def check_bs_identity(self):
        # equity ≈ equity_capital + reserves (the Screener BS split).
        rows = self._q(
            """
            WITH latest AS (
              SELECT symbol, MAX(year) y FROM financials WHERE quarter=0 GROUP BY symbol)
            SELECT f.symbol, f.equity, f.equity_capital, f.reserves
            FROM financials f JOIN latest l ON f.symbol=l.symbol AND f.year=l.y AND f.quarter=0
            WHERE f.equity IS NOT NULL AND f.equity_capital IS NOT NULL
              AND f.reserves IS NOT NULL AND f.equity<>0
            """)
        bad = []
        for sym, eq, ec, res in rows:
            if abs(eq - (ec + res)) / abs(eq) > BS_IDENTITY_TOL:
                bad.append(sym)
        if bad:
            self.flag("bs_identity", "WARN",
                      f"{len(bad)} companies where equity ≠ equity_capital+reserves "
                      f"(>{int(BS_IDENTITY_TOL*100)}%); e.g. {', '.join(bad[:8])}",
                      value=len(bad))

    def check_tax_consistency(self):
        # PAT = PBT − tax. Negative tax (credits / deferred-tax assets) is NORMAL,
        # so PAT>PBT alone is NOT flagged. We flag only an IMPLAUSIBLE effective
        # tax rate (PBT−PAT)/PBT outside [TAX_RATE_MIN, TAX_RATE_MAX] — the figures
        # don't reconcile even after allowing negative tax (likely a swapped/
        # mis-scraped line). A true identity check would need an independently
        # sourced tax line; until then this band catches the genuine outliers.
        rows = self._q(
            """
            WITH latest AS (
              SELECT symbol, MAX(year) y FROM financials WHERE quarter=0 GROUP BY symbol)
            SELECT f.symbol, f.profit_before_tax, f.net_profit
            FROM financials f JOIN latest l ON f.symbol=l.symbol AND f.year=l.y AND f.quarter=0
            WHERE f.profit_before_tax IS NOT NULL AND f.net_profit IS NOT NULL
              AND f.profit_before_tax > 0
            """)
        bad = []
        for sym, pbt, pat in rows:
            if pbt < TAX_MATERIAL_PBT_CR:      # skip small-base % artefacts
                continue
            rate = (pbt - pat) / pbt          # effective tax rate; <0 = tax credit
            if rate < TAX_RATE_MIN or rate > TAX_RATE_MAX:
                bad.append((sym, rate))
        for sym, rate in sorted(bad, key=lambda x: x[1])[:10]:
            self.flag("tax_consistency", "WARN",
                      f"effective tax rate {rate*100:.0f}% — PBT/PAT don't reconcile (verify)",
                      scope="symbol", symbol=sym, value=round(rate * 100, 1))
        if len(bad) > 10:
            self.flag("tax_consistency", "INFO",
                      f"{len(bad)} companies with implausible effective tax rate", value=len(bad))

    def check_stock_completeness(self):
        """Per-stock completeness score (0–100%) across ALL active FY years of
        financials + price/shareholding presence, dead-date-aware. Full-replaces the
        `stock_completeness` report table (Postgres) + emits a few summary flags.
        Set-based: ~4 DuckDB reads + Python aggregation over the universe."""
        floor, lag, dead_days = COMPLETENESS_FIN_FLOOR_FY, COMPLETENESS_FY_LAG, COMPLETENESS_DEAD_DAYS
        cur_fy = _fy_of(self.today)
        zero_impl = COMPLETENESS_ZERO_IMPLAUSIBLE

        # 1) financials present-count + absent-field detail per (symbol, FY)
        fin_rows = self._q(
            "SELECT symbol, year, " + ", ".join(COMPLETENESS_REQUIRED) +
            " FROM financials WHERE quarter=0 AND year>=?", [floor])
        present_count, absent, fin_years = {}, {}, {}
        for r in fin_rows:
            sym, yr, vals = r[0], r[1], r[2:]
            pc, ab = 0, []
            for f, v in zip(COMPLETENESS_REQUIRED, vals):
                ok = v is not None and not (f in zero_impl and v == 0)
                if ok:
                    pc += 1
                else:
                    ab.append(f"FY{yr}.{f}" + ("=0" if v == 0 else " null"))
            present_count[(sym, yr)] = pc
            absent[(sym, yr)] = ab
            fin_years.setdefault(sym, []).append(yr)

        # 2) price window per symbol; 3) shareholding presence
        px = {r[0]: (_to_date(r[1]), _to_date(r[2]))
              for r in self._q("SELECT symbol, MIN(date), MAX(date) FROM prices GROUP BY symbol")}
        sh = {r[0] for r in self._q("SELECT DISTINCT symbol FROM shareholding")}

        # 4) companies + meta (exchange/cap_category are ALTER-added → defensive)
        cols = {r[1] for r in self._q("PRAGMA table_info('companies')")}
        exsel = "exchange" if "exchange" in cols else "NULL"
        capsel = "cap_category" if "cap_category" in cols else "NULL"
        comp = self._q(f"SELECT symbol, listing_date, {exsel}, {capsel} FROM companies")

        rows_out = []
        live = below50 = miss_year = dead_n = 0
        score_sum = 0.0
        for sym, listing, exch, cap in comp:
            first_px, last_px = px.get(sym, (None, None))
            never = last_px is None
            is_dead = (last_px is not None) and ((self.today - last_px).days > dead_days)
            last_px_fy = _fy_of(last_px) if last_px is not None else None
            first_fy = floor
            ld = _to_date(listing)
            if ld:
                first_fy = max(floor, _fy_of(ld))
            if never:
                fyrs = fin_years.get(sym)
                last_req = min(max(fyrs), cur_fy - lag) if fyrs else None
            elif is_dead:
                last_req = last_px_fy
            else:
                last_req = min(last_px_fy, cur_fy - lag)
            years = list(range(first_fy, last_req + 1)) if (last_req is not None and last_req >= first_fy) else []

            exp_fin = len(years) * len(COMPLETENESS_REQUIRED)
            pres_fin = sum(present_count.get((sym, y), 0) for y in years)
            exp_price = 0 if (is_dead or never) else 1
            pres_price = 1 if exp_price and not never else 0
            exp_sh, pres_sh = 1, (1 if sym in sh else 0)
            expected = exp_fin + exp_price + exp_sh
            present = pres_fin + pres_price + pres_sh

            miss = []
            for y in years:
                if (sym, y) not in present_count:
                    miss.append(f"FY{y} missing")
                else:
                    miss.extend(absent[(sym, y)])
            if pres_sh == 0:
                miss.append("no shareholding")
            if never:
                miss.append("never loaded / no prices")
            missing_count = len(miss)
            has_missing_year = any((sym, y) not in present_count for y in years)

            score = None if (never and exp_fin == 0) else (round(100.0 * present / expected, 1) if expected > 0 else None)
            rows_out.append({
                "symbol": sym, "score": score, "expected": expected, "present": present,
                "missing_count": missing_count, "missing_json": miss[:COMPLETENESS_MISSING_CAP],
                "first_fy": first_fy, "last_active_fy": last_req, "is_dead": bool(is_dead),
                "exchange": exch, "cap_category": cap})

            if is_dead:
                dead_n += 1
            elif not never:
                live += 1
                if score is not None:
                    score_sum += score
                    if score < 50:
                        below50 += 1
                if has_missing_year:
                    miss_year += 1

        self._write_completeness(rows_out)
        # Summary flags only (per-stock detail lives in the report table, not dq_issues).
        if below50:
            self.flag("completeness_low", "WARN",
                      f"{below50} live stocks < 50% complete (see Completeness report)", value=below50)
        if miss_year:
            self.flag("completeness_missing_years", "WARN",
                      f"{miss_year} live stocks missing ≥1 annual FY year", value=miss_year)
        avg = round(score_sum / live, 1) if live else 0
        self.flag("completeness_summary", "INFO",
                  f"avg completeness {avg}% across {live} live stocks; {dead_n} dead excluded", value=avg)

    def _write_completeness(self, rows: list[dict]) -> None:
        """Full-replace the stock_completeness report table (shared-cache Postgres).
        Best-effort: a PG outage degrades to 'no report', never aborts the DQ run."""
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent / "era-server"))
            _load_env()
            from db.engine import CacheSessionLocal       # type: ignore
            from db.models import StockCompleteness        # type: ignore
            from sqlalchemy import text                    # type: ignore
            with CacheSessionLocal() as s:
                s.execute(text("TRUNCATE TABLE stock_completeness"))
                if rows:
                    s.bulk_insert_mappings(StockCompleteness, rows)
                s.commit()
            print(f"[dq] stock_completeness written: {len(rows)} rows", file=sys.stderr, flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[dq] stock_completeness write skipped: {e}", file=sys.stderr, flush=True)

    def run_all(self, dq):
        checks = [
            self.check_price_freshness, self.check_recent_price_coverage,
            self.check_nonpositive_prices, self.check_price_outliers, self.check_orphan_symbols,
            lambda: self.check_financials_null_rates(dq), self.check_stale_financials,
            self.check_shareholding_sums, self.check_bs_identity, self.check_tax_consistency,
            self.check_stock_completeness,
        ]
        for chk in checks:
            name = getattr(chk, "__name__", "lambda")
            try:
                chk()
            except Exception as e:  # noqa: BLE001 — one bad check shouldn't abort the run
                self.flag(name, "INFO", f"check errored: {e!r}")


class DQStore:
    """Separate DuckDB for flags + null-rate baselines (no lock on analytics DB)."""
    def __init__(self, path: str, run_ts: datetime):
        self.con = duckdb.connect(path)
        self.run_ts = run_ts
        self.con.execute("""
            CREATE TABLE IF NOT EXISTS dq_runs(
              run_ts TIMESTAMP, total INTEGER, errors INTEGER, warns INTEGER)""")
        self.con.execute("""
            CREATE TABLE IF NOT EXISTS dq_flags(
              run_ts TIMESTAMP, check_name VARCHAR, severity VARCHAR,
              scope VARCHAR, symbol VARCHAR, detail VARCHAR, value DOUBLE)""")
        self.con.execute("""
            CREATE TABLE IF NOT EXISTS dq_null_rates(
              run_ts TIMESTAMP, field VARCHAR, rate DOUBLE)""")
        self._pending_rates: list[tuple] = []

    def prev_null_rates(self) -> dict:
        rows = self.con.execute(
            "SELECT field, rate FROM dq_null_rates WHERE run_ts=("
            "SELECT MAX(run_ts) FROM dq_null_rates)").fetchall()
        return {f: r for f, r in rows}

    def record_null_rate(self, field: str, rate: float):
        self._pending_rates.append((self.run_ts, field, rate))

    def persist(self, flags: list[dict]):
        errs = sum(1 for f in flags if f["severity"] == "ERROR")
        warns = sum(1 for f in flags if f["severity"] == "WARN")
        self.con.execute("INSERT INTO dq_runs VALUES (?,?,?,?)",
                         [self.run_ts, len(flags), errs, warns])
        if flags:
            self.con.executemany(
                "INSERT INTO dq_flags VALUES (?,?,?,?,?,?,?)",
                [(self.run_ts, f["check"], f["severity"], f["scope"],
                  f["symbol"], f["detail"], f["value"]) for f in flags])
        if self._pending_rates:
            self.con.executemany("INSERT INTO dq_null_rates VALUES (?,?,?)", self._pending_rates)

    def close(self):
        self.con.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="india_market.duckdb")
    ap.add_argument("--dq-db", default="data_quality.duckdb")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--today", default=None, help="override 'today' (YYYY-MM-DD) for tests")
    ap.add_argument("--trigger", default="cron", help="run origin recorded in dq_runs (cron|manual|api)")
    ap.add_argument("--no-postgres", action="store_true", help="skip the shared-cache Postgres sync")
    ap.add_argument("--no-alert", action="store_true", help="never send Slack/email even on errors")
    args = ap.parse_args()

    if not Path(args.db).exists():
        print(f"ERROR: analytics DB not found: {args.db}", file=sys.stderr)
        return 3

    today = (datetime.strptime(args.today, "%Y-%m-%d").date()
             if args.today else datetime.now().date())
    run_ts = datetime.now()

    con = duckdb.connect(args.db, read_only=True)
    dq_store = DQStore(args.dq_db, run_ts)
    dq = DQ(con, today)
    dq.run_all(dq_store)
    dq_store.persist(dq.flags)
    con.close()

    errs = [f for f in dq.flags if f["severity"] == "ERROR"]
    warns = [f for f in dq.flags if f["severity"] == "WARN"]

    if args.json:
        print(json.dumps({"run_ts": run_ts.isoformat(), "errors": len(errs),
                          "warns": len(warns), "flags": dq.flags}, default=str))
    else:
        print(f"\n=== ERA data-quality report — {run_ts:%Y-%m-%d %H:%M} ===")
        print(f"ERRORS: {len(errs)}   WARNINGS: {len(warns)}   total flags: {len(dq.flags)}\n")
        for sev in ("ERROR", "WARN", "INFO"):
            group = [f for f in dq.flags if f["severity"] == sev]
            if not group:
                continue
            print(f"── {sev} ({len(group)}) ──")
            for f in group:
                tag = f"[{f['symbol']}] " if f["symbol"] else ""
                print(f"  {f['check']}: {tag}{f['detail']}")
            print()

    dq_store.close()

    # Reconcile into the shared-cache Postgres (powers the admin panel).
    if not args.no_postgres:
        sync_to_postgres(dq.flags, run_ts, args.trigger)

    # Alert on errors (Slack + email), with counts + a link to the panel.
    if errs and not args.no_alert:
        send_alerts(errs, warns, run_ts)

    return 3 if errs else 2 if warns else 0


def _admin_emails() -> list[str]:
    """Recipients = users with role='admin' (the same people who can see the
    panel). Queried via CacheSessionLocal → era_prod, which is the prod app DB,
    so this returns the prod admins without needing DB_TARGET. Graceful []."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "era-server"))
        _load_env()
        from db.engine import CacheSessionLocal       # type: ignore
        from db.models import User                    # type: ignore
        from sqlalchemy import select
        with CacheSessionLocal() as s:
            rows = s.execute(select(User.email).where(User.role == "admin")).scalars().all()
        return [e for e in rows if e and "@" in e]
    except Exception as e:  # noqa: BLE001
        print(f"[dq] admin-email lookup failed: {e}", file=sys.stderr, flush=True)
        return []


def send_alerts(errs: list[dict], warns: list[dict], run_ts: datetime) -> None:
    import os
    _load_env()   # make sure RESEND_API_KEY / ERA_ALERT_* are loaded (repo-root .env)
    panel = os.getenv("ERA_PANEL_URL", "https://intrynsic.ai/admin/data-quality")
    line = (f"⚠️ ERA data-quality: {len(errs)} ERROR, {len(warns)} WARN "
            f"({run_ts:%Y-%m-%d %H:%M}). Panel: {panel}")
    hook = os.getenv("ERA_ALERT_WEBHOOK", "").strip()
    if hook:
        try:
            import requests
            requests.post(hook, json={"text": line}, timeout=10)
        except Exception as e:  # noqa: BLE001
            print(f"[dq] slack alert failed: {e}", file=sys.stderr, flush=True)
    key = os.getenv("RESEND_API_KEY", "").strip()
    # Recipients: DB admins (primary) ∪ ERA_ALERT_EMAILS (optional extras);
    # fall back to ERA_ADMIN_EMAIL only if both are empty.
    env_extra = [e.strip() for e in os.getenv("ERA_ALERT_EMAILS", "").split(",")
                 if e.strip() and "@" in e]
    recipients = sorted(set(_admin_emails()) | set(env_extra))
    if not recipients:
        fb = os.getenv("ERA_ADMIN_EMAIL", "").strip()
        recipients = [fb] if "@" in fb else []
    if key and recipients:
        try:
            import resend
            resend.api_key = key
            items = "".join(
                f"<li><b>{e['check']}</b> {(e.get('symbol') or '')}: {e['detail']}</li>"
                for e in errs[:25])
            html = (f"<h3>ERA data-quality alert</h3>"
                    f"<p>{len(errs)} ERROR, {len(warns)} WARN at {run_ts:%Y-%m-%d %H:%M}.</p>"
                    f"<ul>{items}</ul>"
                    f'<p><a href="{panel}">Open the Data-Quality panel →</a></p>')
            resend.Emails.send({
                "from": "Intrynsic <hello@intrynsic.ai>", "to": recipients,
                "subject": f"⚠️ ERA data-quality: {len(errs)} errors", "html": html})
        except Exception as e:  # noqa: BLE001
            print(f"[dq] email alert failed: {e}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    sys.exit(main())
