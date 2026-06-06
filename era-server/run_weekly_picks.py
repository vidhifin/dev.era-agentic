#!/usr/bin/env python3
"""
run_weekly_picks.py — Weekly ERA stock pick engine (Pipeline 2).

Runs every Monday morning. Skips NSE holidays.
All pick logic lives in recommendations_route._execute_weekly_picks() —
this script is just a CLI entry point with a Monday/holiday guard.

Schedule:
  Embedded : main.py background thread fires automatically every Monday
  macOS    : launchd via com.era.weekly_picks.plist (Monday 08:00 IST)
  Linux    : cron via era_cron_setup.sh             (Monday 02:30 UTC)

CLI flags:
  --user          user_id / email for Layer 0 personalisation
  --force         re-run even if picks already exist this week
  --no-day-check  skip Monday/holiday guard (useful for testing)
"""

import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ---------------------------------------------------------------------------
# NSE trading holidays 2025–2026
# ---------------------------------------------------------------------------
NSE_HOLIDAYS = {
    date(2025, 1, 26), date(2025, 2, 26), date(2025, 3, 14),
    date(2025, 3, 31), date(2025, 4, 10), date(2025, 4, 14),
    date(2025, 4, 18), date(2025, 5, 1),  date(2025, 8, 15),
    date(2025, 8, 27), date(2025, 10, 2), date(2025, 10, 20),
    date(2025, 10, 21),date(2025, 11, 5), date(2025, 12, 25),
    date(2026, 1, 26), date(2026, 2, 26), date(2026, 3, 20),
    date(2026, 4, 3),  date(2026, 4, 14), date(2026, 4, 21),
    date(2026, 5, 1),  date(2026, 8, 15), date(2026, 9, 16),
    date(2026, 10, 2), date(2026, 11, 9), date(2026, 11, 10),
    date(2026, 12, 25),
}


def is_monday_trading_day(today: date = None) -> bool:
    today = today or date.today()
    return today.weekday() == 0 and today not in NSE_HOLIDAYS


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="ERA weekly stock pick engine")
    parser.add_argument("--user",         default="default", help="user_id / email")
    parser.add_argument("--force",        action="store_true", help="re-run even if picks exist this week")
    parser.add_argument("--no-day-check", action="store_true", help="skip Monday/holiday guard")
    args = parser.parse_args()

    today = date.today()
    if not args.no_day_check and not is_monday_trading_day(today):
        print(
            f"[weekly_picks] {today} ({today.strftime('%A')}) is not a Monday trading day — skipping.\n"
            f"Use --no-day-check to override.",
            flush=True,
        )
        sys.exit(0)

    # Resolve user from config if not passed
    user_id = args.user
    if user_id == "default":
        try:
            import yaml
            from pathlib import Path
            cfg_path = Path(__file__).parent / "alerts" / "config.yaml"
            with open(cfg_path, encoding="utf-8") as f:
                cfg = yaml.safe_load(f)
            user_id = cfg.get("user", {}).get("email", "default") or "default"
        except Exception:
            pass

    # Pick logic now lives in the async sync_picks() endpoint (recommendations_route
    # was overhauled — _execute_weekly_picks was removed, user_id concept dropped).
    import asyncio
    from recommendations_route import sync_picks
    result = asyncio.run(sync_picks(force=args.force))

    if result.get("already_synced_this_week"):
        print(f"[weekly_picks] Already synced this week. Next run: {result['next_sync']}")
    elif result.get("ok"):
        print(f"[weekly_picks] Done — {result['total']} picks logged for {result['week_start']}")
        if result.get("errors"):
            print(f"[weekly_picks] Errors: {result['errors']}")
    else:
        print(f"[weekly_picks] Failed: {result.get('error')}")
        sys.exit(1)
