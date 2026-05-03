#!/usr/bin/env python3
"""
run_dip.py — Entry point for launchd dip monitor job.
Scheduled every 15 min, 09:15–15:30 IST via com.era.dip_monitor.plist
The script itself checks market hours and exits early if outside window.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from alerts.dip_monitor import run

if __name__ == "__main__":
    run()
