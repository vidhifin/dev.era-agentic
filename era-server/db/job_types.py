"""Registry of data-fetch job types for the Data-Operations console.

Single source of truth mapping a job_type key → how it runs and what inputs it
accepts. Used by:
  - cron_run_logger.py  — to label/validate cron runs written to data_runs
  - data_ops_route.py   — GET /api/admin/data/job-types (drives the UI inputs)
  - data_worker.py (Phase 2) — to build the india_market.py invocation

Kept as a plain dict (not a DB enum) so adding a job is a one-line change and the
`data_runs.job_type` column stays a free String for forward-compat.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Optional


@dataclass(frozen=True)
class JobSpec:
    key: str
    label: str
    description: str
    # The india_market.py / script invocation template (argv after the python exe).
    # Phase-1 is read-only — these are recorded for the worker built in Phase 2.
    argv: tuple[str, ...]
    needs_write_lock: bool       # writes DuckDB → must go through the copy-swap worker
    supports_symbols: bool       # accepts a company subset (--symbols-file)
    supports_date_range: bool    # accepts --date-from / --date-to
    supports_merge_mode: bool    # accepts --merge-mode overwrite|append|coalesce
    est_minutes: int
    schedule: Optional[str] = None   # human note on the cron cadence, if any
    # Which DuckDB this job writes — selects the copy-swap target + API reopen handle.
    # "india_market" (default analytics DB) or "era_docs" (the DocRAG store).
    target_db: str = "india_market"
    supports_scope: bool = False     # accepts --scope company|sector|all (+ --sector)
    # Concurrency lane. The worker runs ONE in-flight job per write-lane (single
    # writer per DuckDB file) but runs the lanes CONCURRENTLY — so an india_market
    # write and an era_docs write progress in parallel. None → derived (below).
    lane: Optional[str] = None

    @property
    def effective_lane(self) -> str:
        if self.lane:
            return self.lane
        if not self.needs_write_lock:
            return "compute"                       # read-only (e.g. data_quality) — N parallel
        return "docs_write" if self.target_db == "era_docs" else "india_write"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["lane"] = self.effective_lane
        return d


_SPECS: tuple[JobSpec, ...] = (
    JobSpec("price_fill_gap", "Daily price fill",
            "Fill the price gap (last date → today) via yfinance.",
            ("india_market.py", "--fill-gap"),
            needs_write_lock=True, supports_symbols=True, supports_date_range=True,
            supports_merge_mode=False, est_minutes=10, schedule="weekdays 11:30 UTC"),
    JobSpec("financials_refresh", "Financials refresh (chunked)",
            "Throttled, resumable Screener re-scrape of companies below the latest FY.",
            ("india_market.py", "--refresh-chunk"),
            needs_write_lock=True, supports_symbols=True, supports_date_range=False,
            supports_merge_mode=True, est_minutes=45),
    JobSpec("financials_reconcile", "Financials reconcile (monthly)",
            "Non-destructive monthly Screener reconciliation.",
            ("cron_refresh_financials.py",),
            needs_write_lock=True, supports_symbols=True, supports_date_range=False,
            supports_merge_mode=True, est_minutes=60, schedule="9th of month"),
    JobSpec("companies_nse", "NSE universe refresh",
            "Refresh the NSE company list (new listings).",
            ("india_market.py", "--companies"),
            needs_write_lock=True, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=3, schedule="weekly Sun 03:00 UTC"),
    JobSpec("companies_bse", "BSE universe refresh",
            "Refresh the BSE-only universe from the BSE List-of-Scrips API.",
            ("load_bse_companies.py",),
            needs_write_lock=True, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=3, schedule="weekly Sun 03:00 UTC"),
    JobSpec("shareholding", "Shareholding refresh",
            "Scrape quarterly promoter/FII/DII/public % from Screener.",
            ("india_market.py", "--shareholding"),
            needs_write_lock=True, supports_symbols=True, supports_date_range=False,
            supports_merge_mode=True, est_minutes=90),
    JobSpec("splits_bonuses", "Splits & bonuses",
            "Ingest splits/bonuses (yfinance history + NSE/BSE labels).",
            ("india_market.py", "--splits"),
            needs_write_lock=True, supports_symbols=True, supports_date_range=False,
            supports_merge_mode=False, est_minutes=20),
    JobSpec("macro_refresh", "Macro data refresh (daily prices)",
            "Refresh macro_data daily market series (USD/INR, Nifty, Sensex, crude, "
            "gold, VIX) from yfinance — feeds the home-page marquee + Macro Explorer.",
            ("build_macro_data.py", "--prices-only"),
            needs_write_lock=True, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=3, schedule="weekdays 12:00 UTC"),
    JobSpec("benchmarks", "Sector benchmarks",
            "Recompute sector benchmark medians from existing financials.",
            ("india_market.py", "--benchmarks"),
            needs_write_lock=True, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=1),
    JobSpec("corp_actions", "Corporate actions",
            "Fetch dividend/corporate-action feeds (NSE).",
            ("india_market.py", "--actions"),
            needs_write_lock=True, supports_symbols=True, supports_date_range=False,
            supports_merge_mode=False, est_minutes=10),
    JobSpec("fix_cash", "Cash fallback (yfinance)",
            "Backfill null cash_equivalents from yfinance.",
            ("india_market.py", "--fix-cash"),
            needs_write_lock=True, supports_symbols=True, supports_date_range=False,
            supports_merge_mode=True, est_minutes=25),
    JobSpec("enrich_gaps", "Enrich valuation gaps",
            "Targeted re-scrape for companies missing valuation fields in the latest FY.",
            ("india_market.py", "--enrich-gaps"),
            needs_write_lock=True, supports_symbols=True, supports_date_range=False,
            supports_merge_mode=True, est_minutes=60),
    JobSpec("cap_refresh", "AMFI cap categories",
            "Refresh Large/Mid/Small cap categories from AMFI.",
            ("cap_refresh.py",),
            needs_write_lock=True, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=1, schedule="semi-annual"),
    JobSpec("data_quality", "Data-quality validation",
            "Run the read-only DQ validation + reconcile the panel.",
            ("data_quality.py",),
            needs_write_lock=False, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=3, schedule="daily, post price fill"),
    JobSpec("doc_ingest", "Fetch company documents (DocRAG)",
            "Fetch + index company documents (annual reports, concalls, results, "
            "announcements) into era_docs.duckdb. Scope: a single company, a sector "
            "(NSE only — BSE has no sector data), or the whole universe.",
            ("batch_ingest.py",),
            needs_write_lock=True, supports_symbols=True, supports_date_range=False,
            supports_merge_mode=False, est_minutes=60, target_db="era_docs",
            supports_scope=True),
    # Admin DB & Backup console (Step 13). db_backup is read-only (a file copy → S3
    # + manifest row, runs in place). db_restore / db_reset_empty WRITE via copy-swap
    # (the engine swaps in the downloaded snapshot / empty shell, keeping a .prev
    # rollback). Their copy-swap target + lane are chosen per-run from params["db"].
    JobSpec("db_backup", "Backup database → S3",
            "Snapshot a live DuckDB (india_market | era_docs) to versioned S3 + record "
            "a manifest row. Read-only — no downtime.",
            ("db_admin.py", "backup"),
            needs_write_lock=False, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=5),
    JobSpec("db_restore", "Restore database from S3",
            "Download a versioned S3 snapshot and atomically swap it in (keeps a .prev "
            "rollback). Destructive — replaces the live DB.",
            ("db_admin.py", "restore"),
            needs_write_lock=True, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=10),
    JobSpec("db_reset_empty", "Reset DB to empty shell (dev only)",
            "Replace the live DB with a fresh schema-only shell. DEV-ONLY.",
            ("db_admin.py", "reset-empty"),
            needs_write_lock=True, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=2),
    # Internal jobs (not user-triggered from the job dropdown; driven by the edit /
    # change-log endpoints). They write the analytics DB via copy-swap too.
    JobSpec("manual_edit", "Manual edit",
            "Edit analytics cells in-portal — snapshotted + revertible.",
            ("apply_edit.py",),
            needs_write_lock=True, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=1),
    JobSpec("revert", "Revert change(s)",
            "Re-apply previous value(s) from the change-log as a new logged change.",
            ("apply_edit.py",),
            needs_write_lock=True, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=1),
    JobSpec("file_ingest", "Ingest uploaded file",
            "Ingest an admin-uploaded CSV to resolve a flagged issue the scraper can't fetch.",
            ("apply_edit.py",),
            needs_write_lock=True, supports_symbols=False, supports_date_range=False,
            supports_merge_mode=False, est_minutes=2),
)

JOB_TYPES: dict[str, JobSpec] = {s.key: s for s in _SPECS}


def get_spec(key: str) -> Optional[JobSpec]:
    return JOB_TYPES.get(key)


def all_specs() -> list[dict]:
    return [s.to_dict() for s in _SPECS]
