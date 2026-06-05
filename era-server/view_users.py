import os
from dotenv import load_dotenv

# Load the same .env file your server uses
load_dotenv(".env")

# Import the Postgres session + ORM model
from sqlalchemy import select
from db.engine import SessionLocal
from db.models import User

def view_users():
    print("Fetching users from Postgres...\n")
    try:
        with SessionLocal() as s:
            users = s.execute(select(User)).scalars().all()

        if not users:
            print("No users found in the database yet!")
            return

        print(f"{'Name':<20} | {'Email':<30} | {'Phone':<15} | {'ID'}")
        print("-" * 100)
        for user in users:
            print(f"{str(user.name):<20} | {str(user.email):<30} | {str(user.phone):<15} | {str(user.id)}")

    except Exception as e:
        print(f"Error fetching users: {e}")

if __name__ == "__main__":
    view_users()
