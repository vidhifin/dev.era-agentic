"""
ERA Broker Auth — persistence + encryption layer.

SQLite DB: era-server/era_broker.db
  broker_connections  — per-user encrypted access tokens (keyed by user_email + broker)
  oauth_states        — short-lived CSRF state tokens for OAuth callbacks

Encryption: Fernet (AES-128-CBC + HMAC-SHA256).
Key derived from BROKER_ENC_KEY env var, falling back to ERA_ADMIN_KEY.
If neither is set, a stable key is derived from the hostname so tokens
survive server restarts but are NOT cryptographically strong — add
BROKER_ENC_KEY to .env for production.

Supported broker slugs:  zerodha | icicibreeze | hdfcsky | angelone
"""

import base64
import hashlib
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

_SERVER_DIR = Path(__file__).parent
load_dotenv(_SERVER_DIR / ".env")

# ── Encryption ────────────────────────────────────────────────────────────────

def _fernet_key() -> bytes:
    """Derive a stable 32-byte Fernet key from env secrets."""
    raw = (
        os.getenv("BROKER_ENC_KEY")
        or os.getenv("ERA_ADMIN_KEY")
        or "era-broker-fallback-key"
    )
    key_bytes = hashlib.sha256(raw.encode()).digest()   # 32 raw bytes
    return base64.urlsafe_b64encode(key_bytes)          # Fernet needs url-safe b64


def _fernet():
    """Return a lazily-constructed Fernet instance."""
    try:
        from cryptography.fernet import Fernet
        return Fernet(_fernet_key())
    except ImportError:
        raise RuntimeError(
            "cryptography package not installed. "
            "Run: pip install cryptography --break-system-packages"
        )


def encrypt_token(plaintext: str) -> str:
    """Encrypt a broker access token for DB storage."""
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt_token(ciphertext: str) -> str:
    """Decrypt a stored broker access token."""
    return _fernet().decrypt(ciphertext.encode()).decode()


# ── Database ──────────────────────────────────────────────────────────────────

_DB_PATH = _SERVER_DIR / "era_broker.db"


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(_DB_PATH))
    c.row_factory = sqlite3.Row
    return c


def _init_db():
    with _conn() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS broker_connections (
                user_email     TEXT    NOT NULL,
                broker         TEXT    NOT NULL,
                access_token   TEXT    NOT NULL,   -- Fernet-encrypted
                token_expiry   TEXT,               -- ISO-8601 or NULL
                meta           TEXT    DEFAULT '{}',  -- JSON: user_name, user_id, etc.
                connected_at   TEXT    NOT NULL,
                updated_at     TEXT    NOT NULL,
                PRIMARY KEY (user_email, broker)
            );

            CREATE TABLE IF NOT EXISTS oauth_states (
                state          TEXT    PRIMARY KEY,
                broker         TEXT    NOT NULL,
                user_email     TEXT    NOT NULL,
                created_at     TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS broker_app_config (
                user_email     TEXT    NOT NULL,
                broker         TEXT    NOT NULL,
                api_key        TEXT    NOT NULL,   -- Fernet-encrypted
                api_secret     TEXT    NOT NULL,   -- Fernet-encrypted
                created_at     TEXT    NOT NULL,
                PRIMARY KEY (user_email, broker)
            );
        """)


_init_db()


# ── broker_connections CRUD ───────────────────────────────────────────────────

SUPPORTED_BROKERS = {"zerodha", "icicibreeze", "hdfcsky", "angelone"}


def save_connection(
    user_email: str,
    broker: str,
    access_token: str,
    token_expiry: Optional[datetime] = None,
    meta: Optional[dict] = None,
) -> None:
    """Upsert a broker connection for a user."""
    broker = broker.lower()
    if broker not in SUPPORTED_BROKERS:
        raise ValueError(f"Unsupported broker: {broker}")

    enc = encrypt_token(access_token)
    expiry_str = token_expiry.isoformat() if token_expiry else None
    meta_str = json.dumps(meta or {})
    now = datetime.utcnow().isoformat()

    with _conn() as db:
        db.execute("""
            INSERT INTO broker_connections
              (user_email, broker, access_token, token_expiry, meta, connected_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_email, broker) DO UPDATE SET
              access_token = excluded.access_token,
              token_expiry = excluded.token_expiry,
              meta         = excluded.meta,
              updated_at   = excluded.updated_at
        """, (user_email, broker, enc, expiry_str, meta_str, now, now))
        db.commit()


def get_connection(user_email: str, broker: str) -> Optional[dict]:
    """
    Return the decrypted connection dict for (user_email, broker), or None.
    Dict keys: broker, access_token (plain), token_expiry (datetime|None), meta (dict), connected_at
    """
    broker = broker.lower()
    with _conn() as db:
        row = db.execute(
            "SELECT * FROM broker_connections WHERE user_email=? AND broker=?",
            (user_email, broker)
        ).fetchone()
    if not row:
        return None

    expiry = None
    if row["token_expiry"]:
        try:
            expiry = datetime.fromisoformat(row["token_expiry"])
        except ValueError:
            pass

    try:
        token = decrypt_token(row["access_token"])
    except Exception:
        return None   # corrupt/mis-keyed — treat as disconnected

    return {
        "broker":        row["broker"],
        "access_token":  token,
        "token_expiry":  expiry,
        "meta":          json.loads(row["meta"] or "{}"),
        "connected_at":  row["connected_at"],
    }


def delete_connection(user_email: str, broker: str) -> bool:
    """Remove a broker connection. Returns True if a row was deleted."""
    broker = broker.lower()
    with _conn() as db:
        cur = db.execute(
            "DELETE FROM broker_connections WHERE user_email=? AND broker=?",
            (user_email, broker)
        )
        db.commit()
    return cur.rowcount > 0


def list_connections(user_email: str) -> list[dict]:
    """Return summary (no token) for all connected brokers for a user."""
    with _conn() as db:
        rows = db.execute(
            "SELECT broker, token_expiry, meta, connected_at FROM broker_connections "
            "WHERE user_email=?",
            (user_email,)
        ).fetchall()
    result = []
    for row in rows:
        expiry = None
        if row["token_expiry"]:
            try:
                expiry = datetime.fromisoformat(row["token_expiry"])
            except ValueError:
                pass
        is_expired = expiry is not None and expiry < datetime.utcnow()
        result.append({
            "broker":       row["broker"],
            "connected_at": row["connected_at"],
            "expires_at":   row["token_expiry"],
            "is_expired":   is_expired,
            "meta":         json.loads(row["meta"] or "{}"),
        })
    return result


def is_token_valid(user_email: str, broker: str) -> bool:
    """
    Quick check: is there a non-expired token for this user+broker?
    Does NOT verify the token with the broker API — just checks local expiry.
    """
    conn = get_connection(user_email, broker)
    if not conn:
        return False
    expiry = conn.get("token_expiry")
    if expiry and expiry < datetime.utcnow():
        return False
    return True


# ── oauth_states CRUD ─────────────────────────────────────────────────────────

_STATE_TTL_MINUTES = 10


def create_oauth_state(broker: str, user_email: str) -> str:
    """Generate a CSRF state token and persist it. Returns the state string."""
    state = secrets.token_urlsafe(24)
    now = datetime.utcnow().isoformat()
    with _conn() as db:
        # Purge stale states older than TTL
        cutoff = (datetime.utcnow() - timedelta(minutes=_STATE_TTL_MINUTES)).isoformat()
        db.execute("DELETE FROM oauth_states WHERE created_at < ?", (cutoff,))
        db.execute(
            "INSERT INTO oauth_states (state, broker, user_email, created_at) VALUES (?,?,?,?)",
            (state, broker, user_email, now)
        )
        db.commit()
    return state


def consume_oauth_state(state: str) -> Optional[dict]:
    """
    Validate and consume a state token (single-use).
    Returns {broker, user_email} or None if invalid/expired.
    """
    cutoff = (datetime.utcnow() - timedelta(minutes=_STATE_TTL_MINUTES)).isoformat()
    with _conn() as db:
        row = db.execute(
            "SELECT broker, user_email, created_at FROM oauth_states WHERE state=?",
            (state,)
        ).fetchone()
        if not row:
            return None
        db.execute("DELETE FROM oauth_states WHERE state=?", (state,))
        db.commit()
        if row["created_at"] < cutoff:
            return None
        return {"broker": row["broker"], "user_email": row["user_email"]}


# ── Current user helper ───────────────────────────────────────────────────────

def current_user(era_user_email: Optional[str]) -> str:
    """
    Return the effective user identity for broker operations.
    Falls back to ERA_ADMIN_EMAIL (or 'era-local-user') when not signed in with Google.
    This makes the broker system work in single-user / dev mode without Google auth.
    """
    if era_user_email and era_user_email.strip():
        return era_user_email.strip().lower()
    return os.getenv("ERA_ADMIN_EMAIL", "era-local-user")


# ── broker_app_config CRUD ────────────────────────────────────────────────────

def save_app_config(user_email: str, broker: str, api_key: str, api_secret: str) -> None:
    """Store encrypted api_key + api_secret for a broker on behalf of a user."""
    broker = broker.lower()
    if broker not in SUPPORTED_BROKERS:
        raise ValueError(f"Unsupported broker: {broker}")
    now = datetime.utcnow().isoformat()
    enc_key    = encrypt_token(api_key)
    enc_secret = encrypt_token(api_secret)
    with _conn() as db:
        db.execute("""
            INSERT INTO broker_app_config (user_email, broker, api_key, api_secret, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_email, broker) DO UPDATE SET
              api_key    = excluded.api_key,
              api_secret = excluded.api_secret
        """, (user_email, broker, enc_key, enc_secret, now))
        db.commit()


def get_app_config(user_email: str, broker: str) -> Optional[dict]:
    """
    Return decrypted {api_key, api_secret} for (user_email, broker).
    Falls back to environment variables if no DB entry exists (dev convenience).
    Returns None if neither DB nor env has credentials.
    """
    broker = broker.lower()
    with _conn() as db:
        row = db.execute(
            "SELECT api_key, api_secret FROM broker_app_config WHERE user_email=? AND broker=?",
            (user_email, broker)
        ).fetchone()

    if row:
        try:
            return {
                "api_key":    decrypt_token(row["api_key"]),
                "api_secret": decrypt_token(row["api_secret"]),
            }
        except Exception:
            pass  # corrupt — fall through to env

    # Fallback: read from .env (developer mode)
    env_map = {
        "zerodha":     ("KITE_API_KEY",          "KITE_API_SECRET"),
        "icicibreeze": ("ICICIBREEZE_API_KEY",    "ICICIBREEZE_API_SECRET"),
        "hdfcsky":     ("HDFCSKY_API_KEY",        "HDFCSKY_API_SECRET"),
        "angelone":    ("ANGELONE_API_KEY",        "ANGELONE_API_SECRET"),
    }
    keys = env_map.get(broker)
    if keys:
        k = os.getenv(keys[0], "").strip()
        s = os.getenv(keys[1], "").strip()
        if k and s:
            return {"api_key": k, "api_secret": s}

    return None


def has_app_config(user_email: str, broker: str) -> bool:
    """True if credentials are available (DB or env)."""
    return get_app_config(user_email, broker) is not None


# ── Startup migration: KITE_ACCESS_TOKEN from .env → DB ──────────────────────

def migrate_kite_env_token(admin_email: str = "era-local-user") -> None:
    """
    One-time migration: if KITE_ACCESS_TOKEN exists in .env and there's no
    zerodha row in broker_connections for admin_email, copy it to the DB.
    Safe to call every startup — no-ops after first run.
    """
    token = os.getenv("KITE_ACCESS_TOKEN", "").strip()
    if not token:
        return
    # Already migrated?
    with _conn() as db:
        existing = db.execute(
            "SELECT 1 FROM broker_connections WHERE user_email=? AND broker='zerodha'",
            (admin_email,)
        ).fetchone()
    if existing:
        return  # Already in DB

    # Kite tokens expire at 7:30am IST next day
    from datetime import timezone
    import pytz
    try:
        ist = pytz.timezone("Asia/Kolkata")
        now_ist = datetime.now(ist)
        expiry_ist = (now_ist + timedelta(days=1)).replace(
            hour=7, minute=30, second=0, microsecond=0
        )
        expiry_utc = expiry_ist.astimezone(timezone.utc).replace(tzinfo=None)
    except Exception:
        expiry_utc = datetime.utcnow() + timedelta(hours=16)  # rough fallback

    save_connection(
        user_email=admin_email,
        broker="zerodha",
        access_token=token,
        token_expiry=expiry_utc,
        meta={"source": "migrated_from_env"},
    )
    print(f"[broker_auth] ✅ Migrated KITE_ACCESS_TOKEN to DB for {admin_email}", flush=True)
