"""Authentication data access — now backed by Postgres (SQLAlchemy).

Auth was previously stored inside the analytical india_market.duckdb via
db_connection.get_db(). It now lives in the app Postgres DB. The public function
interface is unchanged, so user_auth_route.py and the WebAuthn routes need no edits.
Schema is owned by Alembic (db/models.py); init_auth_db() is kept as a harmless
no-op for backward compatibility with main.py's startup call.
"""
from sqlalchemy import delete, select, update

from db.engine import SessionLocal
from db.models import OtpCode, User, WebAuthnCredential


def init_auth_db():
    """No-op: auth schema is managed by Alembic now (kept for call-site compat)."""
    print("[Auth] Using Postgres auth tables (schema managed by Alembic).")


def _user_dict(u: User):
    return {"id": u.id, "name": u.name, "email": u.email,
            "phone": u.phone, "password_hash": u.password_hash,
            "phone_verified": bool(getattr(u, "phone_verified", False)),
            "created_at": getattr(u, "created_at", None),
            "role": getattr(u, "role", None) or "customer"}


def get_user_by_email(email: str):
    with SessionLocal() as s:
        u = s.scalar(select(User).where(User.email == email))
        return _user_dict(u) if u else None


def get_user_by_phone(phone: str):
    with SessionLocal() as s:
        u = s.scalar(select(User).where(User.phone == phone))
        return _user_dict(u) if u else None


def get_user_by_id(user_id: str):
    with SessionLocal() as s:
        u = s.get(User, user_id)
        return _user_dict(u) if u else None


def create_user(user_id: str, name: str, email: str, phone: str, password_hash: str, created_at: float):
    with SessionLocal() as s:
        s.add(User(id=user_id, name=name, email=email, phone=phone,
                   password_hash=password_hash, created_at=created_at))
        s.commit()


def update_user_name(user_id: str, name: str):
    with SessionLocal() as s:
        s.execute(update(User).where(User.id == user_id).values(name=name))
        s.commit()


# 'data_admin' = privileged data-operations access (Data-Ops console: trigger
# fetches, edit/revert market data). 'admin' is the superset (also gets data ops).
VALID_ROLES = ("customer", "admin", "data_admin")


def set_user_role(email: str, role: str) -> bool:
    """Set a user's access role by email. Returns True if a row was updated."""
    if role not in VALID_ROLES:
        raise ValueError(f"role must be one of {VALID_ROLES}, got {role!r}")
    with SessionLocal() as s:
        res = s.execute(update(User).where(User.email == email).values(role=role))
        s.commit()
        return res.rowcount > 0


def update_user_phone(user_id: str, phone: str, verified: bool = False):
    """Set a user's phone. Defaults to UNVERIFIED — the caller marks it verified
    only after an OTP challenge succeeds (see set_phone_verified)."""
    with SessionLocal() as s:
        s.execute(update(User).where(User.id == user_id)
                  .values(phone=phone, phone_verified=verified))
        s.commit()


def set_phone_verified(user_id: str, verified: bool = True):
    """Flip the phone_verified flag (after a successful OTP verification)."""
    with SessionLocal() as s:
        s.execute(update(User).where(User.id == user_id)
                  .values(phone_verified=verified))
        s.commit()


def is_phone_verified(phone: str) -> bool:
    """True only if some account owns this phone AND has verified it. Used to
    gate any non-OTP WhatsApp send to a user's number."""
    if not phone:
        return False
    with SessionLocal() as s:
        u = s.scalar(select(User).where(User.phone == phone))
        return bool(u and getattr(u, "phone_verified", False))


def delete_user(user_id: str):
    with SessionLocal() as s:
        u = s.get(User, user_id)
        if u and u.phone:
            s.execute(delete(OtpCode).where(OtpCode.phone == u.phone))
        s.execute(delete(WebAuthnCredential).where(WebAuthnCredential.user_id == user_id))
        s.execute(delete(User).where(User.id == user_id))
        s.commit()


def update_user_password(contact: str, new_password_hash: str, is_email: bool):
    with SessionLocal() as s:
        col = User.email if is_email else User.phone
        s.execute(update(User).where(col == contact).values(password_hash=new_password_hash))
        s.commit()


def set_otp(phone: str, otp: str, expires_at: float,
            purpose: str | None = None,
            last_sent_at: float | None = None,
            send_count: int = 1):
    """Upsert the active OTP for a phone, recording anti-spam metadata
    (last_sent_at / send_count / purpose). One active code per phone."""
    with SessionLocal() as s:
        s.execute(delete(OtpCode).where(OtpCode.phone == phone))
        s.add(OtpCode(phone=phone, otp=otp, expires_at=expires_at,
                      purpose=purpose, last_sent_at=last_sent_at,
                      send_count=send_count))
        s.commit()


def get_otp(phone: str):
    with SessionLocal() as s:
        o = s.get(OtpCode, phone)
        if not o:
            return None
        return {"otp": o.otp, "expires_at": o.expires_at,
                "purpose": o.purpose, "last_sent_at": o.last_sent_at,
                "send_count": o.send_count or 0}


def clear_otp(phone: str):
    with SessionLocal() as s:
        s.execute(delete(OtpCode).where(OtpCode.phone == phone))
        s.commit()


# -- WebAuthn --

def save_webauthn_credential(credential_id: str, user_id: str, public_key: str, sign_count: int):
    with SessionLocal() as s:
        s.add(WebAuthnCredential(credential_id=credential_id, user_id=user_id,
                                 public_key=public_key, sign_count=sign_count))
        s.commit()


def get_webauthn_credentials_by_user(user_id: str):
    with SessionLocal() as s:
        rows = s.scalars(select(WebAuthnCredential).where(WebAuthnCredential.user_id == user_id)).all()
        return [{"credential_id": r.credential_id, "public_key": r.public_key, "sign_count": r.sign_count} for r in rows]


def get_webauthn_credential(credential_id: str):
    with SessionLocal() as s:
        r = s.get(WebAuthnCredential, credential_id)
        return {"user_id": r.user_id, "public_key": r.public_key, "sign_count": r.sign_count} if r else None


def update_webauthn_sign_count(credential_id: str, sign_count: int):
    with SessionLocal() as s:
        s.execute(update(WebAuthnCredential).where(WebAuthnCredential.credential_id == credential_id).values(sign_count=sign_count))
        s.commit()
