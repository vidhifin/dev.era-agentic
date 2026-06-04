import os
from dotenv import load_dotenv

# Load the same .env file your server uses
load_dotenv(".env")

# Import your database connection logic
from db_connection import get_db

def view_users():
    print("Fetching users from DuckDB...\n")
    try:
        conn = get_db()
        # Fetch all columns except the password hash for security
        users = conn.execute("SELECT id, name, email, phone FROM users").fetchall()
        
        if not users:
            print("No users found in the database yet!")
            return
            
        print(f"{'Name':<20} | {'Email':<30} | {'Phone':<15} | {'ID'}")
        print("-" * 100)
        for user in users:
            uid, name, email, phone = user
            print(f"{str(name):<20} | {str(email):<30} | {str(phone):<15} | {str(uid)}")
            
    except Exception as e:
        print(f"Error fetching users: {e}")

if __name__ == "__main__":
    view_users()
