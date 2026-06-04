import os
import uuid
import time
import random
import jwt
import datetime
import base64
import json
import httpx
from fastapi import APIRouter, HTTPException, status, BackgroundTasks, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, EmailStr
from passlib.context import CryptContext

from authentication_database import (
    init_auth_db, get_user_by_email, get_user_by_phone, get_user_by_id, 
    create_user, set_otp, get_otp, clear_otp, update_user_password
)

router = APIRouter(prefix="/api/auth", tags=["User Authentication"])

# JWT Settings
JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-jwt-key-era-agentic-2026")
JWT_ALGORITHM = "HS256"
security = HTTPBearer()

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

def get_plivo_client():
    try:
        import plivo
        auth_id = os.getenv("PLIVO_AUTH_ID")
        auth_token = os.getenv("PLIVO_AUTH_TOKEN")
        if not auth_id or not auth_token:
            return None
        return plivo.RestClient(auth_id, auth_token)
    except ImportError:
        log_auth("[Auth] Plivo package not installed.", is_error=True)
        return None

def send_plivo_whatsapp(phone: str, otp: str):
    plivo_client = get_plivo_client()
    if not plivo_client:
        log_auth(f"[Auth] Plivo credentials not configured, skipping WhatsApp send", is_error=True)
        # --- ADDED FOR DEV MODE ---
        print("\n" + "="*50)
        print(f"📞 MOCK WHATSAPP SENT TO: {phone}")
        print(f"🔐 YOUR OTP CODE IS: \033[92m{otp}\033[0m")
        print("="*50 + "\n")
        return
        
    src_raw = os.getenv("PLIVO_WHATSAPP_FROM", "+919981421683").replace(" ", "")
    if not src_raw.startswith("+"):
        src_raw = "+" + src_raw
        
    src_number = f"whatsapp:{src_raw}"
    dst_number = f"whatsapp:{phone}"
    
    message = f"Your ERA AI verification code is {otp}. Do not share this code with anyone."
    
    import requests
    from requests.auth import HTTPBasicAuth
    
    auth_id = os.getenv("PLIVO_AUTH_ID")
    auth_token = os.getenv("PLIVO_AUTH_TOKEN")
    
    try:
        log_auth(f"[Auth] Background task: Sending WhatsApp OTP to {dst_number} via Plivo REST API (Source: {src_number})...")
        response = requests.post(
            f"https://api.plivo.com/v1/Account/{auth_id}/Message/",
            auth=HTTPBasicAuth(auth_id, auth_token),
            json={
                "src": src_number,
                "dst": dst_number,
                "text": message,
                "type": "whatsapp"
            }
        )
        log_auth(f"[Auth] Plivo response: {response.status_code} - {response.text}")
    except Exception as e:
        log_auth(f"[Auth] Background Plivo WhatsApp error: {e}", is_error=True)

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

    html_content = f"""
    <div style="font-family: sans-serif; max-width: 600px; margin: 0 auto;">
        <h2>Verify your ERA Dashboard account</h2>
        <p>Your verification code is:</p>
        <h1 style="color: #4285F4; letter-spacing: 5px;">{otp}</h1>
        <p>This code will expire in 5 minutes. If you didn't request this, please ignore this email.</p>
    </div>
    """

    try:
        async with httpx.AsyncClient() as client:
            res = await client.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {resend_key}"},
                json={
                    "from": "ERA Agentic <onboarding@resend.dev>",
                    "to": [email],
                    "subject": "Your ERA Verification Code",
                    "html": html_content
                }
            )
            log_auth(f"[Auth] Resend response: {res.status_code} {res.text}")
    except Exception as e:
        log_auth(f"[Auth] Background Resend error: {e}", is_error=True)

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
def verify_email_otp(req: VerifyEmailRequest):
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
    
    token = jwt.encode({"sub": user["id"], "email": user["email"], "exp": now + 86400 * 2}, JWT_SECRET, algorithm=JWT_ALGORITHM)
    
    return {
        "message": "User created successfully",
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"]}
    }

@router.post("/login")
def login(req: LoginRequest):
    user = get_user_by_email(req.email)
    if not user:
        raise HTTPException(status_code=400, detail="Invalid email or password")
    
    if not user.get("password_hash") or not pwd_context.verify(req.password, user["password_hash"]):
        raise HTTPException(status_code=400, detail="Invalid email or password")
    
    now = time.time()
    token = jwt.encode({"sub": user["id"], "email": user["email"], "phone": user["phone"], "exp": now + 86400 * 2}, JWT_SECRET, algorithm=JWT_ALGORITHM)
    
    return {
        "message": "Login successful",
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"], "phone": user["phone"]}
    }

@router.post("/google-login")
async def google_login(req: GithubLoginRequest):
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
    
    if not client_id or not client_secret:
        raise HTTPException(status_code=500, detail="Google Client ID/Secret not configured on server")

    # 1. Exchange code for access token
    async with httpx.AsyncClient() as client:
        token_res = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": req.code,
                "grant_type": "authorization_code",
                "redirect_uri": "http://localhost:3000/login"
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

    # 4. Issue ERA Token
    token = jwt.encode({"sub": user["id"], "email": user["email"], "phone": user["phone"], "exp": now + 86400 * 2}, JWT_SECRET, algorithm=JWT_ALGORITHM)

    return {
        "message": "Google Login successful",
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"], "phone": user["phone"]}
    }

@router.post("/github-login")
async def github_login(req: GithubLoginRequest):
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

    # 4. Issue ERA Token
    token = jwt.encode({"sub": user["id"], "email": user["email"], "phone": user["phone"], "exp": now + 86400 * 2}, JWT_SECRET, algorithm=JWT_ALGORITHM)

    return {
        "message": "GitHub Login successful",
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"], "phone": user["phone"]}
    }

@router.post("/send-otp")
def send_otp(req: PhoneRequest, background_tasks: BackgroundTasks):
    phone = req.phone
    if phone and not phone.startswith("+"):
        phone = "+91" + phone
        
    otp = str(random.randint(100000, 999999))
    expires_at = time.time() + 300  # 5 minutes
    
    try:
        set_otp(phone, otp, expires_at)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
        
    background_tasks.add_task(send_plivo_whatsapp, phone, otp)
    return {"message": "OTP sent successfully"}

@router.post("/verify-otp")
def verify_otp(req: VerifyOTPRequest):
    phone = req.phone
    if phone and not phone.startswith("+"):
        phone = "+91" + phone
        
    try:
        res = get_otp(phone)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
        
    if not res:
        raise HTTPException(status_code=400, detail="No OTP requested for this number")
        
    db_otp, expires_at = res["otp"], res["expires_at"]
    if time.time() > expires_at:
        raise HTTPException(status_code=400, detail="OTP expired")
        
    if db_otp != req.token:
        raise HTTPException(status_code=400, detail="Invalid OTP")
        
    # Clear the OTP
    clear_otp(phone)
    
    # Login or Register
    user = get_user_by_phone(phone)
    now = time.time()
    
    if not user:
        user_id = str(uuid.uuid4())
        create_user(user_id, "User " + phone[-4:], None, phone, "", now)
        user = get_user_by_phone(phone)
        
    token = jwt.encode({"sub": user["id"], "phone": user["phone"], "exp": now + 86400 * 2}, JWT_SECRET, algorithm=JWT_ALGORITHM)
    
    return {
        "message": "OTP verified successfully",
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "phone": user["phone"]}
    }

@router.post("/forgot-password")
def forgot_password(req: ForgotPasswordRequest, background_tasks: BackgroundTasks):
    contact = req.contact
    if req.type == "phone":
        if contact and not contact.startswith("+"):
            contact = "+91" + contact
        user = get_user_by_phone(contact)
    else:
        user = get_user_by_email(contact)

    if not user:
        raise HTTPException(status_code=404, detail="Account not found")

    otp = str(random.randint(100000, 999999))
    expires_at = time.time() + 300  # 5 minutes
    
    try:
        set_otp(contact, otp, expires_at)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

    if req.type == "phone":
        background_tasks.add_task(send_plivo_whatsapp, contact, otp)
    else:
        background_tasks.add_task(send_resend_email, contact, otp)

    return {"message": "OTP sent successfully"}

@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest):
    contact = req.contact
    if req.type == "phone":
        if contact and not contact.startswith("+"):
            contact = "+91" + contact

    try:
        res = get_otp(contact)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

    if not res:
        raise HTTPException(status_code=400, detail="No OTP requested")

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
def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=401, detail="Invalid token")
            
        user = get_user_by_id(user_id)
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
            
        return {"id": user["id"], "name": user["name"], "email": user["email"], "phone": user["phone"]}
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")
