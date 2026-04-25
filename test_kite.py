#!/usr/bin/env python3
"""
Zerodha Kite Connect — standalone token test
Run this directly in terminal to test OAuth independent of the Flask server.

Steps:
  1. Run:  python3 test_kite.py
  2. Open the URL it prints in your browser
  3. Log in to Zerodha
  4. After redirect, copy the FULL callback URL from your browser address bar
  5. Paste it here when prompted
"""
import os, sys, re

# Load era-server/.env (where KITE_API_KEY etc. live)
script_dir = os.path.dirname(os.path.abspath(__file__))
env_path   = os.path.join(script_dir, "era-server", ".env")
if not os.path.exists(env_path):
    # Fallback: root .env
    env_path = os.path.join(script_dir, ".env")

with open(env_path) as f:
    for line in f:
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip())

api_key    = os.environ.get("KITE_API_KEY",    "").strip()
api_secret = os.environ.get("KITE_API_SECRET", "").strip()

if not api_key or not api_secret:
    print("❌  KITE_API_KEY or KITE_API_SECRET not found in .env")
    sys.exit(1)

print(f"\n✅  API Key loaded:    {api_key}")
print(f"✅  API Secret loaded: {api_secret[:6]}...{api_secret[-4:]}\n")

try:
    from kiteconnect import KiteConnect
except ImportError:
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install",
                           "--quiet", "--break-system-packages", "kiteconnect"])
    from kiteconnect import KiteConnect

kite = KiteConnect(api_key=api_key)
login_url = kite.login_url()

print("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
print("STEP 1: Open this URL in your browser and log in:")
print(f"\n  {login_url}\n")
print("STEP 2: After login, Zerodha redirects to localhost.")
print("  Your browser will show an error (server not running) — that's fine.")
print("  Copy the FULL URL from the address bar.\n")
print("  It looks like:")
print("  http://localhost:5050/zerodha/callback?request_token=XXXX&status=success\n")
print("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")

callback_url = input("Paste the full callback URL here: ").strip()

# Extract request_token
match = re.search(r"request_token=([^&]+)", callback_url)
if not match:
    print("❌  Could not find request_token in URL")
    sys.exit(1)

request_token = match.group(1).strip()
print(f"\n✅  request_token: {request_token[:12]}...{request_token[-4:]}")

print("\nExchanging token with Zerodha...")
try:
    data = kite.generate_session(request_token, api_secret=api_secret)
    access_token = data.get("access_token", "")
    user_name    = data.get("user_name", "")
    print(f"\n✅  SUCCESS!")
    print(f"   User:         {user_name}")
    print(f"   Access token: {access_token[:16]}...{access_token[-4:]}")

    # Save to era-server/.env so the ERA server picks it up automatically
    env_lines = []
    found = False
    with open(env_path) as f:
        for line in f:
            if line.strip().startswith("KITE_ACCESS_TOKEN="):
                env_lines.append(f"KITE_ACCESS_TOKEN={access_token}\n")
                found = True
            else:
                env_lines.append(line)
    if not found:
        env_lines.append(f"KITE_ACCESS_TOKEN={access_token}\n")
    with open(env_path, "w") as f:
        f.writelines(env_lines)

    print(f"\n✅  Access token saved to {env_path}")
    print("   Now restart the ERA server (python3 era-server/main.py)")
    print("   Your portfolio will appear automatically on the card.\n")

except Exception as e:
    print(f"\n❌  FAILED: {e}")
    print("\nCommon causes:")
    print("  - request_token already used (run the script again for a fresh one)")
    print("  - Wrong API secret in .env")
    print("  - Took too long between login and paste (token expires quickly)")
