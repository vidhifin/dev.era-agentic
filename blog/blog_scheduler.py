"""
ERA Blog Scheduler
Automatically runs the Gemini blog agent at 10:00 AM and 5:00 PM IST every day.

Usage:
  python blog_scheduler.py            # start the daemon (runs forever)
  python blog_scheduler.py --now      # run immediately once, then exit
  python blog_scheduler.py --test     # dry-run: log schedule times but don't call Gemini

The script uses the system clock. If your machine runs in IST (UTC+5:30), the times
are used as-is. If it runs in UTC, set TZ_OFFSET_HOURS=5.5 in your .env file.

Logs are written to:  blog/logs/scheduler_YYYY-MM-DD.log
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# ── Paths & config ────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent

# Add base dir to path so blog_agent imports work
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from dotenv import load_dotenv
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

_CFG_PATH = BASE_DIR / "blog_config.json"
with open(_CFG_PATH) as f:
    _CFG = json.load(f)

SCHEDULE_TIMES = _CFG.get("schedule_times_ist", ["10:00", "17:00"])  # HH:MM in IST

# ── IST timezone ──────────────────────────────────────────────────────────────
try:
    IST = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    # Fallback: construct a fixed-offset timezone
    IST = timezone(timedelta(hours=5, minutes=30))

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

def _get_logger() -> logging.Logger:
    today = datetime.now(IST).strftime("%Y-%m-%d")
    log_file = LOG_DIR / f"scheduler_{today}.log"
    logger = logging.getLogger("era_blog_scheduler")
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        fmt = logging.Formatter("[%(asctime)s] %(levelname)s  %(message)s",
                                datefmt="%Y-%m-%d %H:%M:%S")
        # File handler
        fh = logging.FileHandler(str(log_file), encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
        # Console handler
        ch = logging.StreamHandler(sys.stdout)
        ch.setFormatter(fmt)
        logger.addHandler(ch)
    return logger


def _now_ist() -> datetime:
    return datetime.now(IST)


def _next_run_times() -> list[datetime]:
    """Return today's (or tomorrow's) schedule datetimes for all configured times."""
    now = _now_ist()
    runs = []
    for t_str in SCHEDULE_TIMES:
        h, m = map(int, t_str.strip().split(":"))
        candidate = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if candidate <= now:
            # Already passed today → schedule for tomorrow
            candidate += timedelta(days=1)
        runs.append(candidate)
    return sorted(runs)


# ── Blog run function ─────────────────────────────────────────────────────────

def run_blog(dry_run: bool = False) -> bool:
    log = _get_logger()
    ts  = _now_ist().strftime("%Y-%m-%d %H:%M IST")
    log.info(f"=== ERA Blog Agent triggered at {ts} ===")

    if dry_run:
        log.info("[DRY RUN] Would call Gemini blog pipeline here.")
        return True

    try:
        from blog_agent import agent_topic_ideator, run_blog_pipeline
        topic = agent_topic_ideator()
        if not topic:
            log.error("Could not determine a blog topic — aborting.")
            return False
        success = run_blog_pipeline(topic)
        if success:
            log.info("Blog published successfully.")
        else:
            log.warning("Blog pipeline returned False (too short / error).")
        return success
    except Exception as e:
        log.exception(f"Unhandled error in blog pipeline: {e}")
        return False


# ── Scheduler loop ────────────────────────────────────────────────────────────

def run_scheduler(dry_run: bool = False):
    log = _get_logger()
    log.info("ERA Blog Scheduler started.")
    log.info(f"Scheduled times (IST): {SCHEDULE_TIMES}")

    while True:
        next_runs = _next_run_times()
        next_run  = next_runs[0]
        now       = _now_ist()
        wait_secs = (next_run - now).total_seconds()

        log.info(f"Next run: {next_run.strftime('%Y-%m-%d %H:%M IST')} (in {wait_secs/60:.1f} min)")

        # Sleep until 30 seconds before the scheduled time, then spin-wait
        if wait_secs > 35:
            time.sleep(wait_secs - 30)

        # Spin-wait for the exact minute
        while _now_ist() < next_run:
            time.sleep(1)

        log.info(f"Firing scheduled run at {_now_ist().strftime('%H:%M:%S IST')}")
        run_blog(dry_run=dry_run)

        # Sleep 90 seconds to avoid double-triggering within the same minute
        time.sleep(90)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ERA Blog Scheduler")
    parser.add_argument("--now",  action="store_true", help="Run once immediately then exit")
    parser.add_argument("--test", action="store_true", help="Dry-run: log schedule without calling Gemini")
    args = parser.parse_args()

    if args.now:
        ok = run_blog(dry_run=args.test)
        sys.exit(0 if ok else 1)

    run_scheduler(dry_run=args.test)
