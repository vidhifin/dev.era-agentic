"""One-time script: create a test user with email/password login."""
import sys, os, uuid, time
sys.path.insert(0, os.path.dirname(__file__))

from passlib.context import CryptContext
from db.engine import SessionLocal
from db.models import User

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

EMAIL    = "test@era.local"
PASSWORD = "test1234"
NAME     = "Test User"

with SessionLocal() as s:
    existing = s.query(User).filter_by(email=EMAIL).first()
    if existing:
        print(f"User already exists: {existing.id}")
    else:
        user = User(
            id=str(uuid.uuid4()),
            name=NAME,
            email=EMAIL,
            password_hash=pwd_context.hash(PASSWORD),
            created_at=time.time(),
            role="customer",
        )
        s.add(user)
        s.commit()
        print(f"Created user: {user.id}  email={EMAIL}  password={PASSWORD}")
