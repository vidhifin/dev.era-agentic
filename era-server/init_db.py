"""
One-time database initialization script.
Run this once on production to create any missing tables defined in db/models.py.

BEFORE RUNNING:
  Make sure your .env file has the correct Postgres connection string:
    DATABASE_URL=postgresql://user:password@host:5432/era-db
  OR:
    DATABASE_URL_PROD=postgresql://user:password@host:5432/era-db
    DB_TARGET=prod

Then run from era-server/:
    python init_db.py

Safe to run multiple times — existing tables are never dropped or modified.
"""
from db.engine import get_engine
from db.models import Base

if __name__ == "__main__":
    engine = get_engine()
    print("[init_db] Creating all tables from ORM models...")
    Base.metadata.create_all(engine)
    print("[init_db] Done. All tables created (existing tables are left unchanged).")
