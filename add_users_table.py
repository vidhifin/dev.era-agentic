import db_config

def add_users_table():
    conn = db_config.connect(read_only=False)
    
    # Create users table
    conn.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
        name VARCHAR,
        email VARCHAR UNIQUE NOT NULL,
        password_hash VARCHAR NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
    print("Users table created successfully.")
    conn.close()

if __name__ == "__main__":
    add_users_table()
