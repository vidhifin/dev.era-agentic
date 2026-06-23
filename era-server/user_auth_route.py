import os
import re
import uuid
import time
import random
import jwt
import datetime
import base64
import json
import httpx
from typing import Optional
from fastapi import APIRouter, HTTPException, status, BackgroundTasks, Depends, Request, Response
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, EmailStr
from passlib.context import CryptContext

from authentication_database import (
    init_auth_db, get_user_by_email, get_user_by_phone, get_user_by_id,
    create_user, set_otp, get_otp, clear_otp, update_user_password,
    update_user_name, update_user_phone, set_phone_verified, is_phone_verified,
    delete_user,
)

router = APIRouter(prefix="/api/auth", tags=["User Authentication"])

# JWT Settings — the secret MUST come from the environment. Never fall back to a
# committed default (that would let anyone forge tokens). Fail closed if unset.
JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    raise RuntimeError(
        "JWT_SECRET is not set — refusing to start with an insecure default. "
        "Set a strong random value (e.g. `openssl rand -hex 32`) in the environment."
    )
JWT_ALGORITHM = "HS256"
TOKEN_TTL_SECONDS = 86400 * 2          # 2 days
AUTH_COOKIE = "era_session"
# Secure (HTTPS-only) cookie by default; only relax for local http via an explicit
# opt-in. Never set AUTH_COOKIE_INSECURE in production.
_COOKIE_SECURE = os.getenv("AUTH_COOKIE_INSECURE", "").lower() not in ("1", "true", "yes")

# Bearer is OPTIONAL now: the web app authenticates via the httpOnly cookie; the
# Chrome extension / API clients keep using Authorization: Bearer.
security = HTTPBearer(auto_error=False)


def _set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=AUTH_COOKIE, value=token, max_age=TOKEN_TTL_SECONDS,
        httponly=True, secure=_COOKIE_SECURE, samesite="lax", path="/",
    )


def _clear_auth_cookie(response: Response) -> None:
    response.delete_cookie(key=AUTH_COOKIE, path="/")


def _issue_token(response: Response, claims: dict) -> str:
    """Sign a JWT (fresh exp) and set it as the httpOnly session cookie."""
    payload = {**claims, "exp": time.time() + TOKEN_TTL_SECONDS}
    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
    _set_auth_cookie(response, token)
    return token


def _extract_token(request: Request, credentials) -> "str | None":
    """Prefer the httpOnly session cookie; fall back to Authorization: Bearer."""
    tok = request.cookies.get(AUTH_COOKIE)
    if tok:
        return tok
    if credentials and getattr(credentials, "credentials", None):
        return credentials.credentials
    return None


def _decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

# Password Hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Run init on module load
init_auth_db()

# ----------------- Pydantic Models -----------------
class SignupRequest(BaseModel):
    name: str
    email: EmailStr
    password: str

class GoogleLoginRequest(BaseModel):
    credential: str

class GithubLoginRequest(BaseModel):
    code: str
    # The exact redirect_uri the frontend used in the OAuth consent request.
    # Google's token exchange requires it to match byte-for-byte, so the client
    # sends it (window.location.origin + "/login") rather than the server
    # assuming a single host — this is what lets dev and prod each use their own
    # callback. Optional for backward compatibility / GitHub (which omits it).
    redirect_uri: Optional[str] = None

class LoginRequest(BaseModel):
    email: str
    password: str

class PhoneRequest(BaseModel):
    phone: str

class VerifyOTPRequest(BaseModel):
    phone: str
    token: str

class VerifyEmailRequest(BaseModel):
    name: str
    email: EmailStr
    password: str
    token: str

class ForgotPasswordRequest(BaseModel):
    contact: str
    type: str # "email" or "phone"

class ResetPasswordRequest(BaseModel):
    contact: str
    type: str
    token: str
    new_password: str

# ----------------- Helper Functions -----------------

def _decode_jwt_payload(token: str) -> dict:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Not a valid JWT token")
    payload_b64 = parts[1]
    payload_b64 += "=" * (4 - len(payload_b64) % 4)
    decoded = base64.urlsafe_b64decode(payload_b64)
    return json.loads(decoded)

def log_auth(message: str, is_error: bool = False):
    print(message)
    try:
        os.makedirs("authentication_logs", exist_ok=True)
        with open("authentication_logs/plivo_sms_hook.log", "a") as f:
            timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            level = "ERROR" if is_error else "INFO"
            f.write(f"[{timestamp}] [{level}] {message}\n")
    except Exception as e:
        print(f"Failed to write to log file: {e}")


# ── Phone normalisation / validation ────────────────────────────────────────
# E.164: leading '+' then 8–15 digits. We reject anything else BEFORE calling
# Plivo (which previously rejected malformed numbers like an 11-digit Indian
# local part, but only after we'd already told the client "OTP sent").
_E164_RE = re.compile(r"^\+\d{8,15}$")


def normalise_phone(raw: str) -> str:
    """Return a validated E.164 phone string, or raise HTTP 400.

    Indian numbers without a country code get +91; a bare/short/over-long number
    (e.g. the 11-digit '98275216823' that Plivo rejects) raises 400 instead of
    being forwarded to Plivo and silently failing."""
    s = re.sub(r"[\s\-()]", "", raw or "")
    if not s:
        raise HTTPException(status_code=400, detail="Phone number is required")
    if not s.startswith("+"):
        digits = s.lstrip("0")
        if digits.startswith("91") and len(digits) == 12:
            s = "+" + digits
        elif len(digits) == 10:
            s = "+91" + digits
        else:
            raise HTTPException(
                status_code=400,
                detail="Enter a valid 10-digit mobile number, or include a country code like +1…")
    if not _E164_RE.match(s):
        raise HTTPException(
            status_code=400,
            detail="Enter a valid phone number with country code, e.g. +919876543210")
    # India-specific sanity: +91 must be followed by exactly 10 digits, 6–9 lead.
    if s.startswith("+91"):
        local = s[3:]
        if len(local) != 10 or local[0] not in "6789":
            raise HTTPException(
                status_code=400, detail="Enter a valid 10-digit Indian mobile number")
    return s


# ── OTP anti-spam (never spam a number) ──────────────────────────────────────
OTP_TTL_SECONDS       = 300     # code validity
OTP_RESEND_COOLDOWN   = 60      # min seconds between two sends to the same number
OTP_MAX_PER_WINDOW    = 5       # max sends to one number within the window
OTP_WINDOW_SECONDS    = 3600    # rolling anti-spam window


def issue_otp(phone: str, purpose: str) -> str:
    """Mint + persist a new OTP for `phone`, enforcing per-number rate limits.

    Raises HTTP 429 if the caller is requesting codes too fast (cooldown) or has
    blown the per-window cap. Returns the 6-digit code so the caller can send it.
    """
    now = time.time()
    existing = get_otp(phone)
    count = 1
    if existing and existing.get("last_sent_at"):
        gap = now - existing["last_sent_at"]
        if gap < OTP_RESEND_COOLDOWN:
            wait = int(OTP_RESEND_COOLDOWN - gap) or 1
            raise HTTPException(
                status_code=429,
                detail=f"Please wait {wait}s before requesting another code.")
        if gap <= OTP_WINDOW_SECONDS:
            count = (existing.get("send_count") or 0) + 1
            if count > OTP_MAX_PER_WINDOW:
                raise HTTPException(
                    status_code=429,
                    detail="Too many code requests. Please try again later.")
        # else: window elapsed → count resets to 1
    otp = str(random.randint(100000, 999999))
    set_otp(phone, otp, now + OTP_TTL_SECONDS,
            purpose=purpose, last_sent_at=now, send_count=count)
    return otp


def send_whatsapp_otp(phone: str, otp: str) -> tuple[bool, str]:
    """Send OTP via Plivo WhatsApp using a pre-approved template.

    Returns (ok, detail) so the caller can surface the real outcome to the client
    instead of blindly reporting success. `detail` is a short, safe summary of
    the Plivo response / failure reason.

    Env vars needed:
      PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN  — Plivo credentials
      PLIVO_WHATSAPP_FROM              — your Plivo WhatsApp sender number (e.g. +1XXXXXXXXXX)
      PLIVO_WHATSAPP_TEMPLATE_NAME     — approved template name (e.g. otp_verification)
      PLIVO_WHATSAPP_TEMPLATE_LANG     — template language code (default: en_US)
    """
    auth_id       = os.getenv("PLIVO_AUTH_ID", "").strip()
    auth_token    = os.getenv("PLIVO_AUTH_TOKEN", "").strip()
    src_number    = os.getenv("PLIVO_WHATSAPP_FROM", "").strip()
    template_name = os.getenv("PLIVO_WHATSAPP_TEMPLATE_NAME", "").strip()
    template_lang = os.getenv("PLIVO_WHATSAPP_TEMPLATE_LANG", "en_US").strip()

    if not auth_id or not auth_token:
        log_auth("[Auth] Plivo credentials not configured — dev-mode console OTP", is_error=True)
        print("\n" + "=" * 50)
        print(f"MOCK WHATSAPP OTP TO: {phone}")
        print(f"OTP: {otp}")
        print("=" * 50 + "\n")
        return True, "dev-console"          # dev mode: code printed to the server log

    if not template_name:
        log_auth("[Auth] PLIVO_WHATSAPP_TEMPLATE_NAME not set — cannot send WhatsApp OTP", is_error=True)
        return False, "WhatsApp template not configured"

    # Phone is already E.164-validated by normalise_phone() upstream.
    dst_number = phone if phone.startswith("+") else "+91" + phone.lstrip("0")

    try:
        import requests as _requests
        log_auth(f"[Auth] Sending WhatsApp OTP to {dst_number} via template '{template_name}'...")
        payload = {
            "src": src_number,
            "dst": dst_number,
            "type": "whatsapp",
            "template": {
                "name": template_name,
                "language": template_lang,
                "components": [
                    {
                        "type": "body",
                        "parameters": [{"type": "text", "text": otp}],
                    }
                ],
            },
        }
        resp = _requests.post(
            "https://api.plivo.com/v1/Account/{}/Message/".format(auth_id),
            json=payload,
            auth=(auth_id, auth_token),
            timeout=10,
        )
        if not resp.ok:
            # Surface Plivo's own error (e.g. "is not a valid phone number").
            try:
                body = resp.json()
                reason = body.get("error") or body.get("message") or resp.text
            except Exception:
                reason = resp.text
            log_auth(f"[Auth] Plivo WhatsApp error {resp.status_code}: {resp.text}", is_error=True)
            return False, f"Provider error ({resp.status_code}): {str(reason)[:160]}"
        response = resp.json()
        log_auth(f"[Auth] Plivo WhatsApp response: {response}")
        return True, response.get("message", "queued")
    except Exception as exc:
        log_auth(f"[Auth] Plivo WhatsApp error: {exc}", is_error=True)
        return False, f"Could not reach the messaging provider: {str(exc)[:160]}"

def _email_layout(inner_html: str) -> str:
    """Shared branded wrapper (header + footer) for all ERA transactional emails."""
    return f"""
    <div style="background:#f4f6fb;padding:32px 0;font-family:-apple-system,'Segoe UI',Roboto,sans-serif;">
      <div style="max-width:520px;margin:0 auto;background:#ffffff;border-radius:14px;overflow:hidden;border:1px solid #e6e9f0;">
        <div style="background:#0f172a;padding:20px 28px;">
          <span style="color:#ffffff;font-size:20px;font-weight:800;letter-spacing:-0.3px;">ERA<span style="color:#4285F4;"> AI</span></span>
        </div>
        <div style="padding:28px;color:#1f2937;font-size:15px;line-height:1.6;">
          {inner_html}
        </div>
        <div style="padding:16px 28px;border-top:1px solid #eef1f6;color:#9aa3b2;font-size:12px;line-height:1.5;">
          ERA — research-grade analytics for Indian equities. This is a research tool, not investment advice.
        </div>
      </div>
    </div>
    """


async def send_resend_email(email: str, otp: str):
    resend_key = os.getenv("RESEND_API_KEY")
    if not resend_key:
        log_auth("[Auth] RESEND_API_KEY not configured, skipping email", is_error=True)
        # --- ADDED FOR DEV MODE ---
        print("\n" + "="*50)
        print(f"📧 MOCK EMAIL SENT TO: {email}")
        print(f"🔐 YOUR OTP CODE IS: \033[92m{otp}\033[0m")
        print("="*50 + "\n")
        return

    html_content = _email_layout(f"""
        <h2 style="margin:0 0 8px;font-size:18px;">Verify your email</h2>
        <p style="margin:0 0 16px;color:#4b5563;">Enter this code to finish signing in to ERA:</p>
        <div style="font-size:30px;font-weight:800;letter-spacing:8px;color:#0f172a;background:#f4f6fb;border-radius:10px;padding:14px 0;text-align:center;">{otp}</div>
        <p style="margin:16px 0 0;color:#9aa3b2;font-size:13px;">This code expires in 5 minutes. If you didn't request it, you can safely ignore this email.</p>
    """)

    try:
        async with httpx.AsyncClient() as client:
            res = await client.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {resend_key}"},
                json={
                    "from": os.getenv("RESEND_FROM_EMAIL", "ERA Agentic <onboarding@resend.dev>"),
                    "to": [email],
                    "subject": "Your ERA Verification Code",
                    "html": html_content
                }
            )
            log_auth(f"[Auth] Resend response: {res.status_code} {res.text}")
    except Exception as e:
        log_auth(f"[Auth] Background Resend error: {e}", is_error=True)

async def send_welcome_email(email: str, name: str = ""):
    """One-time welcome email sent right after a NEW account is created.
    Best-effort — never blocks or fails signup (runs as a background task)."""
    if not email:
        return
    resend_key = os.getenv("RESEND_API_KEY")
    if not resend_key:
        log_auth(f"[Auth] RESEND_API_KEY not configured, skipping welcome email to {email}", is_error=True)
        return

    first = (name or "").strip().split(" ")[0] if name else "there"
    app_url = os.getenv("APP_BASE_URL", "https://intrynsic.ai")
    html_content = _email_layout(f"""
        <h2 style="margin:0 0 8px;font-size:18px;">Welcome to ERA, {first} 👋</h2>
        <p style="margin:0 0 16px;color:#4b5563;">Your account is all set. ERA gives you research-grade analytics on
        2,300+ NSE-listed companies — valuations, financials, promise-vs-delivery scores,
        sector &amp; macro views, and an AI research assistant.</p>
        <p style="margin:24px 0;">
          <a href="{app_url}/dashboard"
             style="background:#4285F4;color:#ffffff;padding:12px 22px;border-radius:8px;text-decoration:none;font-weight:600;display:inline-block;">
             Open your dashboard
          </a>
        </p>
        <p style="margin:0;color:#9aa3b2;font-size:13px;">You're receiving this because you just created an ERA account.</p>
    """)
    try:
        async with httpx.AsyncClient() as client:
            res = await client.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {resend_key}"},
                json={
                    "from": os.getenv("RESEND_FROM_EMAIL", "ERA Agentic <onboarding@resend.dev>"),
                    "to": [email],
                    "subject": "Welcome to ERA 🎉",
                    "html": html_content,
                },
            )
            log_auth(f"[Auth] Welcome email to {email}: {res.status_code}")
    except Exception as e:
        log_auth(f"[Auth] Welcome email error: {e}", is_error=True)

# ----------------- Routes -----------------

@router.post("/send-email-otp")
def send_email_otp(req: SignupRequest, background_tasks: BackgroundTasks):
    if get_user_by_email(req.email):
        raise HTTPException(status_code=400, detail="Email already registered")
    
    otp = str(random.randint(100000, 999999))
    expires_at = time.time() + 300  # 5 minutes
    
    try:
        # We reuse set_otp which deletes any existing OTP for this 'contact_id'
        set_otp(req.email, otp, expires_at)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
        
    background_tasks.add_task(send_resend_email, req.email, otp)
    return {"message": "Email OTP sent successfully"}

@router.post("/verify-email-otp")
def verify_email_otp(req: VerifyEmailRequest, response: Response, background_tasks: BackgroundTasks):
    if get_user_by_email(req.email):
        raise HTTPException(status_code=400, detail="Email already registered")
        
    try:
        res = get_otp(req.email)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
        
    if not res:
        raise HTTPException(status_code=400, detail="No OTP requested for this email")
        
    db_otp, expires_at = res["otp"], res["expires_at"]
    if time.time() > expires_at:
        raise HTTPException(status_code=400, detail="OTP expired")
        
    if db_otp != req.token:
        raise HTTPException(status_code=400, detail="Invalid OTP")
        
    # Clear the OTP
    clear_otp(req.email)
    
    # Create the user
    user_id = str(uuid.uuid4())
    hashed_password = pwd_context.hash(req.password)
    now = time.time()
    
    try:
        create_user(user_id, req.name, req.email, None, hashed_password, now)
        user = get_user_by_email(req.email)
    except Exception as e:
        raise HTTPException(status_code=500, detail="Database error: " + str(e))
    
    # Brand-new account → one-time welcome email (best-effort, non-blocking).
    background_tasks.add_task(send_welcome_email, user["email"], user.get("name") or req.name)

    token = _issue_token(response, {"sub": user["id"], "email": user["email"]})

    return {
        "message": "User created successfully",
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"]}
    }

@router.post("/login")
def login(req: LoginRequest, response: Response):
    user = get_user_by_email(req.email)
    if not user:
        raise HTTPException(status_code=400, detail="Invalid email or password")
    
    if not user.get("password_hash") or not pwd_context.verify(req.password, user["password_hash"]):
        raise HTTPException(status_code=400, detail="Invalid email or password")
    
    now = time.time()
    token = _issue_token(response, {"sub": user["id"], "email": user["email"], "phone": user["phone"]})
    
    return {
        "message": "Login successful",
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"], "phone": user["phone"]}
    }

@router.post("/google-login")
async def google_login(req: GithubLoginRequest, response: Response, background_tasks: BackgroundTasks):
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
    
    if not client_id or not client_secret:
        raise HTTPException(status_code=500, detail="Google Client ID/Secret not configured on server")

    # Must match the redirect_uri the frontend used in the consent request
    # exactly. Prefer the client-supplied value (per-host: intrynsic.ai vs
    # dev.intrynsic.ai); fall back to FRONTEND_URL/login for older clients.
    redirect_uri = req.redirect_uri or f"{os.getenv('FRONTEND_URL', 'http://localhost:3000')}/login"

    # 1. Exchange code for access token
    async with httpx.AsyncClient() as client:
        token_res = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": req.code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri
            }
        )
        token_data = token_res.json()
        
    access_token = token_data.get("access_token")
    if not access_token:
        raise HTTPException(status_code=400, detail=f"Failed to get Google token: {token_data}")

    # 2. Fetch user profile
    async with httpx.AsyncClient() as client:
        user_res = await client.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {access_token}"}
        )
        user_data = user_res.json()
        
    email = user_data.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Could not retrieve email from Google")
        
    name = user_data.get("name") or "Google User"
    
    # 3. Handle user in our DuckDB
    user = get_user_by_email(email)
    now = time.time()

    if not user:
        user_id = str(uuid.uuid4())
        create_user(user_id, name, email, None, "", now)
        user = get_user_by_email(email)
        # First-time OAuth signup → one-time welcome email (best-effort).
        background_tasks.add_task(send_welcome_email, email, name)

    # 4. Issue ERA Token
    token = _issue_token(response, {"sub": user["id"], "email": user["email"], "phone": user["phone"]})

    return {
        "message": "Google Login successful",
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"], "phone": user["phone"]}
    }

@router.post("/github-login")
async def github_login(req: GithubLoginRequest, response: Response, background_tasks: BackgroundTasks):
    client_id = os.getenv("GITHUB_CLIENT_ID")
    client_secret = os.getenv("GITHUB_CLIENT_SECRET")
    
    if not client_id or not client_secret:
        raise HTTPException(status_code=500, detail="GitHub Client ID/Secret not configured on server")

    # 1. Exchange code for access token
    async with httpx.AsyncClient() as client:
        token_res = await client.post(
            "https://github.com/login/oauth/access_token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": req.code
            },
            headers={"Accept": "application/json"}
        )
        token_data = token_res.json()
        
    access_token = token_data.get("access_token")
    if not access_token:
        raise HTTPException(status_code=400, detail=f"Failed to get GitHub token: {token_data}")

    # 2. Fetch user profile
    async with httpx.AsyncClient() as client:
        user_res = await client.get(
            "https://api.github.com/user",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        )
        user_data = user_res.json()
        
        # GitHub might hide the email in the profile, so fetch emails explicitly if needed
        email = user_data.get("email")
        if not email:
            email_res = await client.get(
                "https://api.github.com/user/emails",
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
            )
            emails = email_res.json()
            primary_email = next((e for e in emails if e.get("primary")), None)
            if primary_email:
                email = primary_email.get("email")
                
    if not email:
        raise HTTPException(status_code=400, detail="Could not retrieve email from GitHub")
        
    name = user_data.get("name") or user_data.get("login") or "GitHub User"
    
    # 3. Handle user in our DuckDB
    user = get_user_by_email(email)
    now = time.time()

    if not user:
        user_id = str(uuid.uuid4())
        create_user(user_id, name, email, None, "", now)
        user = get_user_by_email(email)
        # First-time OAuth signup → one-time welcome email (best-effort).
        background_tasks.add_task(send_welcome_email, email, name)

    # 4. Issue ERA Token
    token = _issue_token(response, {"sub": user["id"], "email": user["email"], "phone": user["phone"]})

    return {
        "message": "GitHub Login successful",
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"], "phone": user["phone"]}
    }

@router.post("/send-otp")
def send_otp(req: PhoneRequest):
    """Send a phone OTP for sign-up OR login.

    - New number (no account)        → send (account is created on verify).
    - Number on a VERIFIED account    → send (login).
    - Number LINKED but UNVERIFIED    → refuse: an unverified linked number must
      be verified from the owner's profile before it can be used to log in.
    The send is synchronous so we can return the real Plivo outcome."""
    phone = normalise_phone(req.phone)

    user = get_user_by_phone(phone)
    if user and not user.get("phone_verified"):
        raise HTTPException(
            status_code=403,
            detail="This number isn't verified yet. Log in with your email or Google, then verify it in your profile to enable phone login.")

    try:
        otp = issue_otp(phone, purpose="login")    # raises 429 if spamming
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

    ok, detail = send_whatsapp_otp(phone, otp)
    if not ok:
        raise HTTPException(status_code=502, detail=f"Couldn't send the code: {detail}")
    return {"message": "OTP sent", "channel": "whatsapp"}

@router.post("/verify-otp")
def verify_otp(req: VerifyOTPRequest, response: Response):
    phone = normalise_phone(req.phone)

    try:
        res = get_otp(phone)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

    if not res:
        raise HTTPException(status_code=400, detail="No OTP requested for this number")
    if res.get("purpose") not in (None, "login"):
        raise HTTPException(status_code=400, detail="This code can't be used to log in")

    db_otp, expires_at = res["otp"], res["expires_at"]
    if time.time() > expires_at:
        raise HTTPException(status_code=400, detail="OTP expired")
    if db_otp != req.token:
        raise HTTPException(status_code=400, detail="Invalid OTP")

    user = get_user_by_phone(phone)
    # A linked-but-unverified number can't be used to log in (must be verified
    # from the profile). send_otp already blocks this; re-check for safety.
    if user and not user.get("phone_verified"):
        raise HTTPException(
            status_code=403,
            detail="This number isn't verified yet. Log in with your email or Google, then verify it in your profile to enable phone login.")

    clear_otp(phone)
    now = time.time()

    # Sign-up: a brand-new number with no account. The OTP just proved ownership,
    # so the new account's phone is created already verified.
    if not user:
        user_id = str(uuid.uuid4())
        create_user(user_id, "User " + phone[-4:], None, phone, "", now)
        set_phone_verified(user_id, True)
        user = get_user_by_phone(phone)

    token = _issue_token(response, {"sub": user["id"], "phone": user["phone"]})

    return {
        "message": "OTP verified successfully",
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "phone": user["phone"]}
    }

@router.post("/forgot-password")
def forgot_password(req: ForgotPasswordRequest, background_tasks: BackgroundTasks):
    contact = req.contact
    if req.type == "phone":
        contact = normalise_phone(contact)
        user = get_user_by_phone(contact)
        # Never WhatsApp a number that isn't a verified account phone.
        if not user or not user.get("phone_verified"):
            raise HTTPException(status_code=404, detail="No verified account found for this number")
    else:
        user = get_user_by_email(contact)
        if not user:
            raise HTTPException(status_code=404, detail="Account not found")

    if req.type == "phone":
        try:
            otp = issue_otp(contact, purpose="reset")   # raises 429 if spamming
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
        ok, detail = send_whatsapp_otp(contact, otp)
        if not ok:
            raise HTTPException(status_code=502, detail=f"Couldn't send the code: {detail}")
    else:
        otp = str(random.randint(100000, 999999))
        try:
            set_otp(contact, otp, time.time() + OTP_TTL_SECONDS, purpose="reset",
                    last_sent_at=time.time())
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
        background_tasks.add_task(send_resend_email, contact, otp)

    return {"message": "OTP sent successfully"}

@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest):
    contact = req.contact
    if req.type == "phone":
        contact = normalise_phone(contact)

    try:
        res = get_otp(contact)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

    if not res:
        raise HTTPException(status_code=400, detail="No OTP requested")
    # A reset must use a code minted for password reset — not a login/verify code.
    if res.get("purpose") not in (None, "reset"):
        raise HTTPException(status_code=400, detail="This code can't be used to reset a password")

    db_otp, expires_at = res["otp"], res["expires_at"]
    if time.time() > expires_at:
        raise HTTPException(status_code=400, detail="OTP expired")

    if db_otp != req.token:
        raise HTTPException(status_code=400, detail="Invalid OTP")

    clear_otp(contact)
    
    hashed_password = pwd_context.hash(req.new_password)
    try:
        update_user_password(contact, hashed_password, is_email=(req.type == "email"))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

    return {"message": "Password reset successfully"}

@router.get("/me")
def get_current_user(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = _extract_token(request, credentials)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = _decode_token(token)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    from authentication_database import get_webauthn_credentials_by_user
    has_passkey = len(get_webauthn_credentials_by_user(user_id)) > 0
    return {"id": user["id"], "name": user["name"], "email": user["email"], "phone": user["phone"],
            "phone_verified": bool(user.get("phone_verified")),
            "role": user.get("role", "customer"), "is_admin": user.get("role") == "admin",
            "is_data_admin": user.get("role") in ("admin", "data_admin"),
            "has_passkey": has_passkey, "created_at": user.get("created_at")}


@router.post("/logout")
def logout(response: Response):
    """Clear the session cookie. (Bearer clients just drop their token.)"""
    _clear_auth_cookie(response)
    return {"message": "Logged out"}


class UpdateProfileRequest(BaseModel):
    name: str = None
    phone: str = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


def _require_auth(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    token = _extract_token(request, credentials)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = _decode_token(token)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


def require_admin(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    """FastAPI dependency: 401 if unauthenticated, 403 if not an admin.

    Reusable across routers for any admin-only feature (the role is read fresh
    from the DB, so promoting/demoting a user takes effect without re-login).
    """
    user = _require_auth(request, credentials)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


# Roles allowed into the Data-Operations console. 'admin' is the superset;
# 'data_admin' is the dedicated privileged-data-ops role.
DATA_OPS_ROLES = ("admin", "data_admin")


def require_data_admin(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    """FastAPI dependency for the Data-Operations console: 401 if unauthenticated,
    403 unless the user's role (read fresh from the DB) is admin or data_admin.

    The role is verified SERVER-SIDE on every request from the signed JWT — a
    user editing a frontend `is_admin`/`is_data_admin` flag gains nothing.
    """
    user = _require_auth(request, credentials)
    if user.get("role") not in DATA_OPS_ROLES:
        raise HTTPException(status_code=403, detail="Data-admin access required")
    return user


# ── Step-up re-authentication for DESTRUCTIVE data ops (apply / revert) ──────
# A short-lived token proving the admin just re-authenticated. Issued by
# /api/auth/stepup (password re-entry today; a passkey assertion can mint the
# same token). require_step_up() gates the destructive endpoints.
STEP_UP_TTL = 300          # 5 minutes
STEP_UP_PURPOSE = "stepup"


def _issue_step_up(user_id: str) -> str:
    return jwt.encode({"sub": user_id, "purpose": STEP_UP_PURPOSE,
                       "exp": time.time() + STEP_UP_TTL}, JWT_SECRET, algorithm=JWT_ALGORITHM)


def require_step_up(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    """Dependency: requires BOTH data-admin auth AND a fresh X-Step-Up token for
    the same user (re-auth within the last few minutes)."""
    user = require_data_admin(request, credentials)
    tok = request.headers.get("X-Step-Up", "")
    # 428 Precondition Required (NOT 401 — 401 makes the web client force a logout).
    if not tok:
        raise HTTPException(status_code=428, detail="step-up required")
    try:
        payload = jwt.decode(tok, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except Exception:
        raise HTTPException(status_code=428, detail="invalid/expired step-up")
    if payload.get("purpose") != STEP_UP_PURPOSE or payload.get("sub") != user["id"]:
        raise HTTPException(status_code=428, detail="invalid step-up")
    return user


class StepUpRequest(BaseModel):
    password: str


@router.post("/stepup")
def step_up(req: StepUpRequest, request: Request,
            credentials: HTTPAuthorizationCredentials = Depends(security)):
    """Re-authenticate (password) → short-lived step-up token for destructive ops."""
    user = _require_auth(request, credentials)
    pwd_hash = user.get("password_hash")
    if not pwd_hash or not pwd_context.verify(req.password, pwd_hash):
        raise HTTPException(status_code=403, detail="re-authentication failed")
    return {"step_up_token": _issue_step_up(user["id"]), "ttl": STEP_UP_TTL}


@router.put("/profile")
def update_profile(req: UpdateProfileRequest, user: dict = Depends(_require_auth)):
    # Phone is NO LONGER set here — it must go through the OTP verify flow
    # (/profile/phone/send-otp → /profile/phone/verify) so we never store an
    # unverified number that could be trusted for login / WhatsApp.
    if req.phone is not None:
        raise HTTPException(
            status_code=400,
            detail="Use the phone verification flow to add a number (/profile/phone/send-otp).")
    if not req.name:
        raise HTTPException(status_code=400, detail="Nothing to update")

    try:
        name = req.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Name cannot be empty")
        if len(name) > 100:
            raise HTTPException(status_code=400, detail="Name too long")
        update_user_name(user["id"], name)
        user["name"] = name
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

    return {"message": "Profile updated", "user": {"id": user["id"], "name": user["name"], "phone": user["phone"]}}


# ── Profile phone verification (two-step, OTP-gated) ─────────────────────────
class ProfilePhoneRequest(BaseModel):
    phone: str


class ProfilePhoneVerifyRequest(BaseModel):
    token: str


def _mask_phone(phone: str) -> str:
    """+919876543210 → +9198****3210 (don't echo the full number back)."""
    if not phone or len(phone) < 6:
        return phone or ""
    return phone[:4] + "****" + phone[-3:]


@router.post("/profile/phone/send-otp")
def profile_phone_send_otp(req: ProfilePhoneRequest, user: dict = Depends(_require_auth)):
    """Step 1: stash the (UNVERIFIED) number on the account and WhatsApp an OTP.
    Sending the verification OTP is the one allowed WhatsApp to an unverified
    number — every other send checks phone_verified first."""
    phone = normalise_phone(req.phone)

    if user.get("phone") == phone and user.get("phone_verified"):
        raise HTTPException(status_code=400, detail="This number is already verified on your account")

    existing = get_user_by_phone(phone)
    if existing and existing["id"] != user["id"]:
        raise HTTPException(status_code=400, detail="This number is already registered to another account")

    try:
        # Store as unverified (overwrites any prior unverified attempt).
        update_user_phone(user["id"], phone, verified=False)
        otp = issue_otp(phone, purpose="verify")     # raises 429 if spamming
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

    ok, detail = send_whatsapp_otp(phone, otp)
    if not ok:
        raise HTTPException(status_code=502, detail=f"Couldn't send the code: {detail}")
    return {"message": "Verification code sent", "phone": _mask_phone(phone)}


@router.post("/profile/phone/verify")
def profile_phone_verify(req: ProfilePhoneVerifyRequest, user: dict = Depends(_require_auth)):
    """Step 2: check the OTP and mark the number verified."""
    phone = user.get("phone")
    if not phone:
        raise HTTPException(status_code=400, detail="Add a phone number first")
    if user.get("phone_verified"):
        return {"message": "Already verified", "phone": phone, "phone_verified": True}

    res = get_otp(phone)
    if not res:
        raise HTTPException(status_code=400, detail="No code requested — tap resend")
    if res.get("purpose") not in (None, "verify"):
        raise HTTPException(status_code=400, detail="This code can't be used to verify your number")
    if time.time() > res["expires_at"]:
        raise HTTPException(status_code=400, detail="Code expired — tap resend")
    if res["otp"] != req.token:
        raise HTTPException(status_code=400, detail="Incorrect code")

    try:
        clear_otp(phone)
        set_phone_verified(user["id"], True)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

    return {"message": "Phone verified", "phone": phone, "phone_verified": True}


@router.put("/change-password")
def change_password(req: ChangePasswordRequest, user: dict = Depends(_require_auth)):
    if not user.get("password_hash"):
        raise HTTPException(status_code=400, detail="Account uses social login — password change not applicable")
    if not pwd_context.verify(req.current_password, user["password_hash"]):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    if len(req.new_password) < 8:
        raise HTTPException(status_code=400, detail="New password must be at least 8 characters")
    hashed = pwd_context.hash(req.new_password)
    contact = user["email"] if user.get("email") else user["phone"]
    is_email = bool(user.get("email"))
    try:
        update_user_password(contact, hashed, is_email=is_email)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
    return {"message": "Password changed successfully"}


@router.delete("/account")
def delete_account(user: dict = Depends(_require_auth)):
    try:
        delete_user(user["id"])
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
    return {"message": "Account deleted"}

# ══════════════════════════════════════════════════════════════════════════════
#  WEBAUTHN (BIOMETRICS / PASSKEY)
# ══════════════════════════════════════════════════════════════════════════════

from webauthn import (
    generate_registration_options,
    verify_registration_response,
    options_to_json,
    base64url_to_bytes,
    generate_authentication_options,
    verify_authentication_response
)
from webauthn.helpers import (
    parse_registration_credential_json,
    parse_authentication_credential_json,
    bytes_to_base64url,
    base64url_to_bytes
)
from webauthn.helpers.structs import (
    RegistrationCredential,
    AuthenticationCredential,
    AuthenticatorSelectionCriteria,
    UserVerificationRequirement,
    AuthenticatorAttachment,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement
)
from authentication_database import (
    save_webauthn_credential,
    get_webauthn_credentials_by_user,
    get_webauthn_credential,
    update_webauthn_sign_count
)
import json

RP_ID = os.getenv("RP_ID", "localhost")
RP_NAME = "ERA Agentic"
ORIGIN = os.getenv("ORIGIN", "http://localhost:3000")

# In-memory storage for challenges (in production, use Redis or DB with TTL)
_webauthn_challenges = {}


def _rp_params(request: Request):
    """Derive (rp_id, origin) from the request host so WebAuthn works on any
    deployed domain (intrynsic.ai / dev.intrynsic.ai) without per-env config.
    Falls back to the RP_ID/ORIGIN env (localhost) for local dev."""
    host = (request.headers.get("host") or "").split(":")[0].strip().lower()
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    if not host or host in ("localhost", "127.0.0.1"):
        return RP_ID, ORIGIN
    return host, f"{proto}://{host}"


@router.get("/webauthn/register/options")
def get_webauthn_register_options(request: Request, user: dict = Depends(_require_auth)):
    try:
        rp_id, _origin = _rp_params(request)
        user_id = user["id"]
        
        # Exclude existing credentials
        existing_creds = get_webauthn_credentials_by_user(user_id)
        exclude_credentials = [
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(c["credential_id"]))
            for c in existing_creds
        ]
        
        options = generate_registration_options(
            rp_id=rp_id,
            rp_name=RP_NAME,
            user_id=user_id.encode("utf-8"),
            user_name=user.get("email") or user.get("phone") or user_id,
            user_display_name=user.get("name") or "User",
            exclude_credentials=exclude_credentials,
            authenticator_selection=AuthenticatorSelectionCriteria(
                authenticator_attachment=AuthenticatorAttachment.PLATFORM, # Force FaceID/TouchID/Windows Hello
                user_verification=UserVerificationRequirement.REQUIRED,
                resident_key=ResidentKeyRequirement.REQUIRED
            )
        )
        
        # Store raw challenge bytes
        _webauthn_challenges[user_id] = options.challenge
        
        options_json = options_to_json(options)
        return json.loads(options_json)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/webauthn/register/verify")
async def verify_webauthn_register(request: Request, user: dict = Depends(_require_auth)):
    try:
        body = await request.json()
        user_id = user["id"]
        
        expected_challenge = _webauthn_challenges.get(user_id)
        if not expected_challenge:
            raise HTTPException(status_code=400, detail="Challenge not found or expired")
            
        rp_id, origin = _rp_params(request)
        verification = verify_registration_response(
            credential=body,
            expected_challenge=expected_challenge,
            expected_origin=origin,
            expected_rp_id=rp_id,
            require_user_verification=True
        )
        
        # Clean up challenge
        del _webauthn_challenges[user_id]
        
        save_webauthn_credential(
            credential_id=bytes_to_base64url(verification.credential_id),
            user_id=user_id,
            public_key=bytes_to_base64url(verification.credential_public_key),
            sign_count=verification.sign_count
        )
        
        return {"message": "Biometric device registered successfully"}
        
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Verification failed: {str(e)}")


class WebAuthnLoginRequest(BaseModel):
    contact: str = ""

@router.post("/webauthn/login/options")
def get_webauthn_login_options(request: Request, req: WebAuthnLoginRequest):
    rp_id, _origin = _rp_params(request)
    contact = req.contact.strip().lower() if req.contact else ""
    
    allow_credentials = None
    if contact:
        user = get_user_by_email(contact)
        if not user:
            user = get_user_by_phone(contact)
            
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
            
        existing_creds = get_webauthn_credentials_by_user(user["id"])
        if not existing_creds:
            raise HTTPException(status_code=400, detail="No biometric credentials registered for this account")
            
        allow_credentials = [
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(c["credential_id"]))
            for c in existing_creds
        ]
    
    try:
        options = generate_authentication_options(
            rp_id=rp_id,
            allow_credentials=allow_credentials,
            user_verification=UserVerificationRequirement.REQUIRED
        )
        
        session_id = str(uuid.uuid4())
        _webauthn_challenges[session_id] = options.challenge
        
        options_dict = json.loads(options_to_json(options))
        options_dict["session_id"] = session_id
        return options_dict
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/webauthn/login/verify")
async def verify_webauthn_login(request: Request, response: Response):
    try:
        data = await request.json()
        session_id = data.get("session_id")
        credential_body = data.get("credential")
        
        if not session_id or not credential_body:
            raise HTTPException(status_code=400, detail="Missing session_id or credential")
            
        expected_challenge = _webauthn_challenges.get(session_id)
        if not expected_challenge:
            raise HTTPException(status_code=400, detail="Challenge not found or expired")
            
        credential_id = credential_body.get("id")
        
        stored_cred = get_webauthn_credential(credential_id)
        if not stored_cred:
            raise HTTPException(status_code=400, detail="Invalid credential")
            
        user = get_user_by_id(stored_cred["user_id"])
        if not user:
            raise HTTPException(status_code=404, detail="User associated with credential not found")
            
        rp_id, origin = _rp_params(request)
        verification = verify_authentication_response(
            credential=credential_body,
            expected_challenge=expected_challenge,
            expected_origin=origin,
            expected_rp_id=rp_id,
            credential_public_key=base64url_to_bytes(stored_cred["public_key"]),
            credential_current_sign_count=stored_cred["sign_count"],
            require_user_verification=True
        )
        
        # Clean up challenge
        del _webauthn_challenges[session_id]
        
        update_webauthn_sign_count(credential_id, verification.new_sign_count)
        
        # Issue standard JWT (from user_auth_route)
        import time
        import jwt
        now = time.time()
        JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-jwt-key-era-agentic-2026")
        JWT_ALGORITHM = "HS256"
        token = _issue_token(response, {"sub": user["id"], "email": user.get("email"), "phone": user.get("phone")})
        
        return {"token": token, "user": {"id": user["id"], "name": user["name"], "email": user.get("email"), "phone": user.get("phone")}}
        
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Biometric verification failed: {str(e)}")
