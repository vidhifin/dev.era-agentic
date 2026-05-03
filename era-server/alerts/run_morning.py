#!/usr/bin/env python3
"""
run_morning.py — Entry point for launchd morning brief job.
Scheduled at 08:00 IST Mon–Fri via com.era.morning_brief.plist
"""
import os, sys

# Ensure era-server is on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from alerts.morning_brief import run

if __name__ == "__main__":
    run()
