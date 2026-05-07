#!/usr/bin/env python3
"""
run_morning.py — Entry point for launchd morning brief job.
Scheduled at 08:00 IST (02:30 UTC) Mon–Fri via com.era.morning_brief.plist

Exits silently on weekends and NSE trading holidays.
"""
import os
import sys
from datetime import date

# Ensure era-server is on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


# ── NSE trading holidays 2025–2026 ────────────────────────────────────────────
# Source: NSE India official holiday calendar.
# Update this list each December for the following year.
NSE_HOLIDAYS = {
    # 2025
    date(2025, 1, 26),   # Republic Day
    date(2025, 2, 26),   # Mahashivratri
    date(2025, 3, 14),   # Holi
    date(2025, 3, 31),   # Id-Ul-Fitr (Ramzan Eid)
    date(2025, 4, 10),   # Shri Ram Navami
    date(2025, 4, 14),   # Dr. Baba Saheb Ambedkar Jayanti
    date(2025, 4, 18),   # Good Friday
    date(2025, 5, 1),    # Maharashtra Day
    date(2025, 8, 15),   # Independence Day
    date(2025, 8, 27),   # Ganesh Chaturthi
    date(2025, 10, 2),   # Mahatma Gandhi Jayanti / Dussehra
    date(2025, 10, 20),  # Diwali Laxmi Pujan
    date(2025, 10, 21),  # Diwali Balipratipada
    date(2025, 11, 5),   # Prakash Gurpurb Sri Guru Nanak Dev Ji
    date(2025, 12, 25),  # Christmas
    # 2026
    date(2026, 1, 26),   # Republic Day
    date(2026, 2, 26),   # Mahashivratri
    date(2026, 3, 20),   # Holi
    date(2026, 4, 3),    # Good Friday
    date(2026, 4, 14),   # Dr. Baba Saheb Ambedkar Jayanti
    date(2026, 4, 21),   # Shri Ram Navami (confirm with NSE closer to date)
    date(2026, 5, 1),    # Maharashtra Day
    date(2026, 8, 15),   # Independence Day
    date(2026, 9, 16),   # Ganesh Chaturthi (approximate)
    date(2026, 10, 2),   # Mahatma Gandhi Jayanti
    date(2026, 11, 9),   # Diwali Laxmi Pujan (approximate)
    date(2026, 11, 10),  # Diwali Balipratipada (approximate)
    date(2026, 12, 25),  # Christmas
}


def is_trading_day(today: date = None) -> bool:
    """Return True if today is an NSE trading day (Mon–Fri, not a holiday)."""
    today = today or date.today()
    if today.weekday() >= 5:      # 5 = Saturday, 6 = Sunday
        return False
    if today in NSE_HOLIDAYS:
        return False
    return True


if __name__ == "__main__":
    today = date.today()

    if not is_trading_day(today):
        day_name = today.strftime("%A")
        print(
            f"[run_morning] {today} is {day_name} / NSE holiday — skipping brief.",
            flush=True,
        )
        sys.exit(0)

    print(f"[run_morning] {today} is a trading day — running morning brief.", flush=True)

    from alerts.morning_brief import run
    run()
