#!/usr/bin/env python3
"""
Test ntfy push notification.
Run AFTER installing the ntfy app and subscribing to: newsimpact-mukul-fintervue
"""
import requests

TOPIC  = "newsimpact-mukul-fintervue"
SERVER = "https://ntfy.sh"

body = (
    "Revenue:       Rs.40,925 Cr   | YoY: +7.9%  | QoQ: +2.1%\n"
    "PAT:           Rs.7,033 Cr    | YoY: +11.8% | QoQ: +3.4%\n"
    "EBITDA Margin: 21.3%          | vs 20.8% last year\n"
    "EPS:           Rs.16.97       | vs Rs.15.17 last year\n"
    "\n"
    "FY27 guidance: 4.5-7% USD revenue growth\n"
    "\n"
    "Verdict: Beat on margins and PAT. Revenue in-line. Guidance is "
    "conservative but manageable given BFSI uncertainty. INR tailwind "
    "added ~150bps to margins."
)

resp = requests.post(
    f"{SERVER}/{TOPIC}",
    data=body.encode("utf-8"),
    headers={
        "Title":    "INFY Q4 FY26 Results",
        "Priority": "high",
        "Tags":     "chart_with_upwards_trend,money_with_wings",
    }
)

if resp.status_code == 200:
    print("✅ Push notification sent! Check the ntfy app on your phone.")
else:
    print(f"❌ Failed: {resp.status_code} — {resp.text}")
