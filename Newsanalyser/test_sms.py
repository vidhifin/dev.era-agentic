#!/usr/bin/env python3
"""
Quick test — sends a real SMS to all numbers via your Twilio account.
Run: python3 test_sms.py
"""
from twilio.rest import Client

ACCOUNT_SID  = "AC7cf387879f59a4e5fae684ee8050de2e"
AUTH_TOKEN   = "ea9c1aecbf1fb69db7f6e49637c2e16d"
FROM_NUMBER  = "+17756288758"
TO_NUMBERS   = ["+919972139318", "+918956372797", "+919899448088"]

client = Client(ACCOUNT_SID, AUTH_TOKEN)

for number in TO_NUMBERS:
    try:
        msg = client.messages.create(
            body="Results declared for TEST (NewsImpact Monitor), check your phone for details.",
            from_=FROM_NUMBER,
            to=number
        )
        print(f"✅ Sent → {number}  |  SID: {msg.sid}  |  Status: {msg.status}")
    except Exception as e:
        print(f"❌ Failed → {number}: {e}")
