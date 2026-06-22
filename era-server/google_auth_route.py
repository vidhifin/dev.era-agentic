"""
Google Sign-In handler for ERA.

Uses Google Identity Services (GIS) for client-side sign-in.
The backend receives a Google id_token (JWT), decodes it to extract
user identity (email + name), and sets session cookies.

No google-auth package required — the JWT payload is just base64-decoded.
For a local internal tool this is sufficient; we only need the identity,
not full cryptographic verification.

─────────────────────────────────────────────────────────────────
SETUP (one-time):
  1. Go to https://console.cloud.google.com
  2. Create a project (or use existing)
  3. APIs & Services → Credentials → Create Credentials → OAuth 2.0 Client ID
  4. Application type: Web application
  5. Authorized JavaScript origins: http://localhost:5050
  6. Copy the Client ID (looks like: 12345-abc.apps.googleusercontent.com)
  7. Add to era-server/.env:
       GOOGLE_CLIENT_ID=12345-abc.apps.googleusercontent.com
─────────────────────────────────────────────────────────────────
"""

import base64
import json
import os

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

router = APIRouter()


def _decode_jwt_payload(token: str) -> dict:
    """Decode a JWT payload (base64url) without signature verification."""
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Not a valid JWT token")
    payload_b64 = parts[1]
    # Fix base64 padding
    payload_b64 += "=" * (4 - len(payload_b64) % 4)
    decoded = base64.urlsafe_b64decode(payload_b64)
    return json.loads(decoded)


class CredentialPayload(BaseModel):
    credential: str


@router.get("/api/google/client_id")
def get_google_client_id():
    """Return the Google OAuth client ID for the frontend to use."""
    client_id = os.getenv("GOOGLE_CLIENT_ID", "")
    return {"client_id": client_id, "configured": bool(client_id)}


@router.get("/api/config/voice")
def get_voice_config():
    """Voice-agent public config, resolved at RUNTIME from the backend env.

    The voice public key + assistant id are fetched here rather than baked in as
    NEXT_PUBLIC_* at build time — a single Next build serves both dev and prod,
    and the dev build pipeline doesn't inject NEXT_PUBLIC_* (that's why the key
    went missing). Values are read from NEXT_PUBLIC_VAPI_* (the names already in
    the env) with un-prefixed fallbacks. The provider name is never returned."""
    public_key   = os.getenv("NEXT_PUBLIC_VAPI_PUBLIC_KEY")   or os.getenv("VAPI_PUBLIC_KEY", "")
    assistant_id = os.getenv("NEXT_PUBLIC_VAPI_ASSISTANT_ID") or os.getenv("VAPI_ASSISTANT_ID", "")
    return {"public_key": public_key, "assistant_id": assistant_id,
            "configured": bool(public_key and assistant_id)}


@router.post("/auth/google/verify")
async def verify_google_credential(req: CredentialPayload, response: Response):
    """
    Verify a Google id_token from the GIS Sign-In flow.
    Decodes the JWT, extracts user identity, sets session cookies.
    """
    if not req.credential:
        return JSONResponse({"error": "No credential provided"}, status_code=400)

    try:
        payload = _decode_jwt_payload(req.credential)
    except ValueError as e:
        return JSONResponse({"error": f"Invalid token: {e}"}, status_code=400)

    email = payload.get("email", "")
    name  = payload.get("name", "")
    sub   = payload.get("sub", "")  # Stable Google user ID

    if not email:
        return JSONResponse({"error": "Token missing email claim"}, status_code=400)

    # Set 30-day session cookies (httponly=False so JS can read name for greeting)
    cookie_opts = dict(max_age=86400 * 30, samesite="lax", path="/")
    response.set_cookie(key="era_user_email", value=email,  httponly=False, **cookie_opts)
    response.set_cookie(key="era_user_name",  value=name,   httponly=False, **cookie_opts)
    response.set_cookie(key="era_user_sub",   value=sub,    httponly=True,  **cookie_opts)

    print(f"[GoogleAuth] Signed in: {email} ({name})", flush=True)

    # ── Persist user profile to Postgres (user_profiles) ─────────────────────
    # (e.g. morning brief uses this to personalise with the user's real name)
    try:
        from datetime import datetime as _datetime
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        from db.engine import SessionLocal
        from db.models import UserProfile

        _now = _datetime.now().isoformat()
        stmt = pg_insert(UserProfile).values(
            user_id=email, email=email, name=name, google_sub=sub,
            created_at=_now, updated_at=_now,
        ).on_conflict_do_update(
            index_elements=["user_id"],
            set_={"email": email, "name": name, "google_sub": sub, "updated_at": _now},
        )
        with SessionLocal() as s:
            s.execute(stmt)
            s.commit()
        print(f"[GoogleAuth] Profile saved to DB for {email}", flush=True)
    except Exception as e:
        print(f"[GoogleAuth] Profile DB save failed (non-fatal): {e}", flush=True)

    return {"ok": True, "email": email, "name": name}


@router.get("/auth/google/user")
async def get_google_user(request: Request):
    """Return the currently signed-in Google user from cookies."""
    email = request.cookies.get("era_user_email", "")
    name  = request.cookies.get("era_user_name", "")
    return {"signed_in": bool(email), "email": email, "name": name}


@router.post("/auth/google/logout")
async def google_logout(response: Response):
    """Clear Google session cookies."""
    for key in ("era_user_email", "era_user_name", "era_user_sub"):
        response.delete_cookie(key, path="/")
    return {"ok": True}
