import os
import time
import uuid
from db_connection import get_db

def init_auth_db():
    """Initialize the authentication tables in DuckDB."""
    try:
        conn = get_db()
        # Create users table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id VARCHAR PRIMARY KEY,
                name VARCHAR,
                email VARCHAR UNIQUE,
                phone VARCHAR UNIQUE,
                password_hash VARCHAR,
                created_at DOUBLE
            )
        """)
        # Create OTP codes table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS otp_codes (
                phone VARCHAR PRIMARY KEY,
                otp VARCHAR,
                expires_at DOUBLE
            )
        """)
        print("[Auth] DuckDB auth tables initialized.")
    except Exception as e:
        print(f"[Auth] Failed to init DuckDB auth tables: {e}")

def get_user_by_email(email: str):
    conn = get_db()
    res = conn.execute("SELECT id, name, email, phone, password_hash FROM users WHERE email = ?", (email,)).fetchone()
    if res:
        return {"id": res[0], "name": res[1], "email": res[2], "phone": res[3], "password_hash": res[4]}
    return None

def get_user_by_phone(phone: str):
    conn = get_db()
    res = conn.execute("SELECT id, name, email, phone, password_hash FROM users WHERE phone = ?", (phone,)).fetchone()
    if res:
        return {"id": res[0], "name": res[1], "email": res[2], "phone": res[3], "password_hash": res[4]}
    return None

def get_user_by_id(user_id: str):
    conn = get_db()
    res = conn.execute("SELECT id, name, email, phone, password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    if res:
        return {"id": res[0], "name": res[1], "email": res[2], "phone": res[3], "password_hash": res[4]}
    return None

def create_user(user_id: str, name: str, email: str, phone: str, password_hash: str, created_at: float):
    conn = get_db()
    conn.execute("""
        INSERT INTO users (id, name, email, phone, password_hash, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (user_id, name, email, phone, password_hash, created_at))

def update_user_password(contact: str, new_password_hash: str, is_email: bool):
    conn = get_db()
    if is_email:
        conn.execute("UPDATE users SET password_hash = ? WHERE email = ?", (new_password_hash, contact))
    else:
        conn.execute("UPDATE users SET password_hash = ? WHERE phone = ?", (new_password_hash, contact))

def set_otp(phone: str, otp: str, expires_at: float):
    conn = get_db()
    conn.execute("DELETE FROM otp_codes WHERE phone = ?", (phone,))
    conn.execute("INSERT INTO otp_codes (phone, otp, expires_at) VALUES (?, ?, ?)", (phone, otp, expires_at))

def get_otp(phone: str):
    conn = get_db()
    res = conn.execute("SELECT otp, expires_at FROM otp_codes WHERE phone = ?", (phone,)).fetchone()
    if res:
        return {"otp": res[0], "expires_at": res[1]}
    return None

def clear_otp(phone: str):
    conn = get_db()
    conn.execute("DELETE FROM otp_codes WHERE phone = ?", (phone,))
