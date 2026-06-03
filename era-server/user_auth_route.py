import sqlite3
import os
import uuid
import time
import jwt
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, EmailStr
from passlib.context import CryptContext
from pymongo import MongoClient

_HERE = os.path.dirname(os.path.abspath(__file__))
_DB_PATH = os.path.join(_HERE, "era_user.db")

router = APIRouter(prefix="/api/auth", tags=["User Authentication"])

# JWT Settings
JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-jwt-key-era-agentic-2026")
JWT_ALGORITHM = "HS256"

# Password Hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# MongoDB Setup
MONGODB_URI = os.getenv("MONGODB_URI")
mongo_client = None
mongo_db = None
if MONGODB_URI:
    try:
        mongo_client = MongoClient(MONGODB_URI)
        mongo_db = mongo_client.get_database("era_agentic")
        print("[Auth] Connected to MongoDB Atlas for User Data")
    except Exception as e:
        print(f"[Auth] MongoDB connection failed: {e}")

class SignupRequest(BaseModel):
    name: str
    email: EmailStr
    password: str

class LoginRequest(BaseModel):
    email: str
    password: str

# ----------------- Helper Functions -----------------

def _get_user_by_email(email: str):
    if mongo_db is not None:
        return mongo_db.users.find_one({"email": email})
    else:
        with sqlite3.connect(_DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute("SELECT id, name, email, password_hash FROM users WHERE email = ?", (email,))
            row = c.fetchone()
            if row:
                return dict(row)
            return None

def _create_user(user_id: str, name: str, email: str, password_hash: str, created_at: float):
    if mongo_db is not None:
        mongo_db.users.insert_one({
            "id": user_id,
            "name": name,
            "email": email,
            "password_hash": password_hash,
            "created_at": created_at
        })
    else:
        with sqlite3.connect(_DB_PATH) as conn:
            c = conn.cursor()
            c.execute("""
                INSERT INTO users (id, name, email, password_hash, created_at)
                VALUES (?, ?, ?, ?, ?)
            """, (user_id, name, email, password_hash, created_at))
            conn.commit()

# ----------------- Routes -----------------

@router.post("/signup")
def signup(req: SignupRequest):
    existing_user = _get_user_by_email(req.email)
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    user_id = str(uuid.uuid4())
    hashed_password = pwd_context.hash(req.password)
    now = time.time()
    
    try:
        _create_user(user_id, req.name, req.email, hashed_password, now)
    except Exception as e:
        raise HTTPException(status_code=500, detail="Database error: " + str(e))
    
    token = jwt.encode({"sub": user_id, "email": req.email, "exp": now + 86400 * 7}, JWT_SECRET, algorithm=JWT_ALGORITHM)
    
    return {
        "message": "User created successfully",
        "token": token,
        "user": {"id": user_id, "name": req.name, "email": req.email}
    }

@router.post("/login")
def login(req: LoginRequest):
    user = _get_user_by_email(req.email)
    if not user:
        raise HTTPException(status_code=400, detail="Invalid email or password")
    
    if not user.get("password_hash") or not pwd_context.verify(req.password, user["password_hash"]):
        raise HTTPException(status_code=400, detail="Invalid email or password")
    
    now = time.time()
    token = jwt.encode({"sub": user["id"], "email": user["email"], "exp": now + 86400 * 7}, JWT_SECRET, algorithm=JWT_ALGORITHM)
    
    return {
        "message": "Login successful",
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"]}
    }
