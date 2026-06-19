"""
One-time database initialization script.
Run this once on production to create any missing tables defined in db/models.py
"""
from db.engine import get_engine
from db.models import Base

if __name__ == "__main__":
    engine = get_engine()
    print("[init_db] Creating all tables from ORM models...")
    Base.metadata.create_all(engine)
    print("[init_db] Done. All tables created (existing tables are left unchanged).")
