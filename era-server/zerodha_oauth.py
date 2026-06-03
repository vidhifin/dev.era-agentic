"""
Zerodha OAuth routes — ported from Desktop/ERA/stock_server.py.

Handles the full Kite Connect login flow:
  GET  /zerodha/login     — HTML login page (OAuth button + manual paste fallback)
  GET  /zerodha/callback  — OAuth redirect handler (auto token exchange)
  POST /zerodha/manual    — Manual request_token form submission
  GET  /zerodha/debug     — Debug page (key validation)

After successful OAuth, KITE_ACCESS_TOKEN is written to era-server/.env
and the user is redirected to / (the stock analyzer dashboard).
"""

import os
import hashlib

from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse

from data_sources.zerodha import _load_env, _update_env_key, KITE_BASE

router = APIRouter()


def _exchange_token(request_token: str) -> HTMLResponse | RedirectResponse:
    """Exchange a Kite request_token for an access_token and persist it."""
    _load_env()
    api_key    = os.environ.get("KITE_API_KEY",    "").strip()
    api_secret = os.environ.get("KITE_API_SECRET", "").strip()

    if not api_key or not api_secret:
        return HTMLResponse(
            "<h3 style='color:#f85149;font-family:sans-serif;padding:40px'>"
            "KITE_API_KEY or KITE_API_SECRET missing in era-server/.env</h3>",
            status_code=400,
        )

    try:
        from kiteconnect import KiteConnect
        kite         = KiteConnect(api_key=api_key)
        session_data = kite.generate_session(request_token, api_secret=api_secret)
        access_token = session_data.get("access_token", "")
        user_name    = session_data.get("user_name", "")
    except Exception as e:
        return HTMLResponse(f"""<!DOCTYPE html>
<html><body style="background:#0d1117;color:#e6edf3;font-family:sans-serif;padding:40px;max-width:500px;margin:auto">
<h3 style="color:#f85149">Token exchange failed</h3>
<pre style="background:#161b22;padding:16px;border-radius:8px;font-size:.8rem">{str(e)}</pre>
<p style="color:#8b949e">The request_token can only be used once and expires quickly after login.
Please <a href="/zerodha/login" style="color:#58a6ff">try again</a> —
paste the token immediately after Zerodha redirects.</p>
</body></html>""", status_code=400)

    if not access_token:
        return HTMLResponse("<h3>No access token in response.</h3>", status_code=400)

    _update_env_key("KITE_ACCESS_TOKEN", access_token)
    print(f"[Zerodha] ✅ Connected — {user_name}", flush=True)
    frontend_url = os.environ.get("FRONTEND_URL", "http://localhost:3000").rstrip("/")
    return RedirectResponse(f"{frontend_url}/?zerodha=connected", status_code=302)


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/zerodha/login", response_class=HTMLResponse)
def zerodha_login():
    _load_env()
    api_key = os.environ.get("KITE_API_KEY", "").strip()
    if not api_key:
        return HTMLResponse(
            "<h3 style='font-family:sans-serif;padding:40px'>KITE_API_KEY not set in era-server/.env</h3>",
            status_code=400,
        )
    login_url = f"https://kite.zerodha.com/connect/login?api_key={api_key}&v=3"
    return HTMLResponse(f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>Connect Zerodha — ERA</title>
<style>
  body{{background:#0d1117;color:#e6edf3;font-family:-apple-system,sans-serif;
       display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0}}
  .box{{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:32px 36px;width:460px}}
  h2{{font-size:1.1rem;color:#58a6ff;margin:0 0 6px}}
  p{{font-size:.85rem;color:#8b949e;margin:0 0 20px;line-height:1.6}}
  .btn{{display:block;width:100%;padding:11px;border-radius:8px;font-size:.9rem;font-weight:600;
        text-align:center;text-decoration:none;cursor:pointer;border:none;box-sizing:border-box}}
  .btn-primary{{background:#1f6feb;color:#fff;margin-bottom:16px}}
  .btn-primary:hover{{background:#388bfd}}
  hr{{border:none;border-top:1px solid #30363d;margin:20px 0}}
  label{{font-size:.8rem;color:#8b949e;display:block;margin-bottom:6px}}
  input{{width:100%;background:#0d1117;border:1px solid #30363d;border-radius:6px;
         color:#e6edf3;padding:9px 12px;font-size:.85rem;outline:none;
         box-sizing:border-box;margin-bottom:10px}}
  input:focus{{border-color:#1f6feb}}
  .btn-secondary{{background:#21262d;color:#e6edf3;border:1px solid #30363d}}
  .step{{font-size:.75rem;color:#484f58;margin-bottom:4px}}
  code{{font-size:.75rem;color:#58a6ff;background:#0d1117;padding:2px 4px;border-radius:3px}}
</style>
</head>
<body>
<div class="box">
  <h2>Connect Zerodha</h2>
  <p>Login to Zerodha, then paste the request_token from the redirect URL.</p>

  <p class="step">Step 1 — Open Zerodha login in a new tab</p>
  <a href="{login_url}" target="_blank" class="btn btn-primary">Open Zerodha Login ↗</a>

  <p class="step">Step 2 — After login, Zerodha redirects here automatically.<br>
  If that fails, copy the <strong>request_token</strong> from the URL bar:<br>
  <code>localhost:5050/zerodha/callback?request_token=<strong>PASTE_THIS</strong></code></p>

  <hr>

  <form method="POST" action="/zerodha/manual">
    <label>Paste your request_token here:</label>
    <input type="text" name="request_token" placeholder="e.g. Kxxxxxxxxxxxxxxxx" required autofocus>
    <button type="submit" class="btn btn-secondary">Exchange Token →</button>
  </form>
</div>
</body>
</html>""")


@router.get("/zerodha/callback")
def zerodha_callback(status: str = "", request_token: str = ""):
    """Kite OAuth redirect — auto-exchanges the request_token."""
    if status != "success" or not request_token.strip():
        return RedirectResponse("/zerodha/login", status_code=302)
    return _exchange_token(request_token.strip())


@router.post("/zerodha/manual")
async def zerodha_manual(request_token: str = Form(...)):
    """Manual token exchange from the login page form."""
    if not request_token.strip():
        return RedirectResponse("/zerodha/login", status_code=302)
    return _exchange_token(request_token.strip())


@router.get("/zerodha/debug", response_class=HTMLResponse)
def zerodha_debug():
    """Debug page — shows loaded key lengths and test checksum."""
    _load_env()
    api_key    = os.environ.get("KITE_API_KEY",    "").strip()
    api_secret = os.environ.get("KITE_API_SECRET", "").strip()
    token      = os.environ.get("KITE_ACCESS_TOKEN", "").strip()

    bad_key    = any(ord(c) > 127 or ord(c) < 32 for c in api_key)
    bad_secret = any(ord(c) > 127 or ord(c) < 32 for c in api_secret)
    test_cs    = hashlib.sha256((api_key + "test_token_123" + api_secret).encode()).hexdigest()

    return HTMLResponse(f"""<pre style="background:#0d1117;color:#e6edf3;padding:24px;font-size:13px;font-family:monospace">
KITE_API_KEY:
  value  = [{api_key}]
  length = {len(api_key)}
  bad chars = {bad_key}

KITE_API_SECRET:
  value  = [{api_secret[:8]}...{api_secret[-6:]}]
  length = {len(api_secret)}
  bad chars = {bad_secret}

KITE_ACCESS_TOKEN:
  set    = {bool(token)}
  length = {len(token)}

Test checksum (for 'test_token_123'):
  {test_cs}
</pre>""")
