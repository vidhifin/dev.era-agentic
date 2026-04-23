#!/usr/bin/env python3
"""
Full end-to-end alert test for NewsImpact Results Monitor.
Simulates a real INFY Q4 FY26 result coming in and fires
notifications through every configured channel.

Run: python3 test_all.py
"""

import json, sys
from pathlib import Path

# ─── Load config ─────────────────────────────────────────────────────────────
CONFIG = Path(__file__).parent / "config.json"
if not CONFIG.exists():
    print("❌  config.json not found. Run from the Newsanalyser folder.")
    sys.exit(1)

cfg = json.loads(CONFIG.read_text())

# ─── Mock result ─────────────────────────────────────────────────────────────
TICKER  = "INFY"
COMPANY = "Infosys"
METRICS = {
    "revenue":     "40925",
    "revenue_yoy": "7.9",
    "revenue_qoq": "2.1",
    "ebitda":      "8717",
    "margin":      "21.3",
    "pat":         "7033",
    "pat_yoy":     "11.8",
    "eps":         "16.97",
}
SUBJECT = "Quarterly Results - Q4 FY26 (January to March 2026)"

DIVIDER = "─" * 55
results = {}

print(f"\n{DIVIDER}")
print(" NewsImpact Monitor — Full Alert Test")
print(f" Simulating: {TICKER} Q4 FY26 Results")
print(DIVIDER)

# ─── 1. ntfy push notification ───────────────────────────────────────────────
print("\n[1/2]  Sending ntfy push notification...")
try:
    import requests

    nc   = cfg.get("ntfy", {})
    url  = f"{nc.get('server','https://ntfy.sh')}/{nc['topic']}"

    body = (
        f"Revenue:  Rs.{METRICS['revenue']} Cr"
        f"  |  YoY: +{METRICS['revenue_yoy']}%"
        f"  |  QoQ: +{METRICS['revenue_qoq']}%\n"
        f"EBITDA:   Rs.{METRICS['ebitda']} Cr"
        f"  |  Margin: {METRICS['margin']}%\n"
        f"PAT:      Rs.{METRICS['pat']} Cr"
        f"  |  YoY: +{METRICS['pat_yoy']}%\n"
        f"EPS:      Rs.{METRICS['eps']}\n"
        f"\n"
        f"Verdict: Steady revenue growth. PAT beat. Margins healthy at {METRICS['margin']}%.\n"
        f"FY27 guidance expected in analyst call.\n"
        f"\nSource: BSE/NSE filing -- verify before acting."
    )

    resp = requests.post(
        url,
        data=body.encode("utf-8"),
        headers={
            "Title":    f"{TICKER} Q4 FY26 Results",
            "Priority": nc.get("priority", "high"),
            "Tags":     "chart_with_upwards_trend,money_with_wings",
        },
        timeout=10
    )

    if resp.status_code == 200:
        print(f"   ✅  ntfy → topic '{nc['topic']}' — push delivered")
        print(f"       All subscribers will see this on their phones now.")
        results["ntfy"] = "OK"
    else:
        print(f"   ❌  ntfy failed: HTTP {resp.status_code} — {resp.text[:80]}")
        results["ntfy"] = f"FAILED ({resp.status_code})"

except Exception as e:
    print(f"   ❌  ntfy error: {e}")
    results["ntfy"] = f"ERROR: {e}"

# ─── 2. SMS to all numbers ────────────────────────────────────────────────────
print("\n[2/2]  Sending SMS via Twilio...")
tc      = cfg.get("twilio", {})
numbers = tc.get("to_numbers") or [tc.get("to_number")]
numbers = [n for n in numbers if n]
sms_msg = f"Results declared for {TICKER} ({COMPANY}), check your phone for details."

try:
    from twilio.rest import Client
    client = Client(tc["account_sid"], tc["auth_token"])

    for number in numbers:
        try:
            msg = client.messages.create(
                body=sms_msg,
                from_=tc["from_number"],
                to=number
            )
            print(f"   ✅  SMS → {number}  |  SID: {msg.sid}  |  Status: {msg.status}")
            results[f"sms_{number}"] = "OK"
        except Exception as e:
            print(f"   ❌  SMS → {number}  FAILED: {e}")
            results[f"sms_{number}"] = f"FAILED: {e}"

except ImportError:
    print("   ❌  twilio not installed — run: pip install twilio")
    for n in numbers:
        results[f"sms_{n}"] = "FAILED: twilio not installed"
except Exception as e:
    print(f"   ❌  Twilio init error: {e}")

# ─── Summary ─────────────────────────────────────────────────────────────────
print(f"\n{DIVIDER}")
print(" Summary")
print(DIVIDER)
all_ok = all("OK" in v for v in results.values())
for channel, status in results.items():
    icon = "✅" if "OK" in status else "❌"
    print(f"  {icon}  {channel:<30} {status}")

print(DIVIDER)
if all_ok:
    print("\n  All channels working. Monitor is ready for live results.\n")
else:
    print("\n  Some channels failed — check errors above.\n")
    if any("verify" in str(v).lower() or "unverified" in str(v).lower()
           for v in results.values()):
        print("  ⚠  Twilio trial: unverified numbers must be added at")
        print("     console.twilio.com → Verified Caller IDs\n")
