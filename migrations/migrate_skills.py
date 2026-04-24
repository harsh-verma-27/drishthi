"""
Migration: remove is_available, add skills JSONB to users table.
Run once: venv/Scripts/python.exe migrate_skills.py
"""
import os
from dotenv import load_dotenv
from sqlalchemy import text
from models import db
from app import create_app

load_dotenv()
app = create_app()

with app.app_context():
    with db.engine.connect() as conn:
        conn.execute(text("ALTER TABLE users DROP COLUMN IF EXISTS is_available"))
        conn.commit()
        print("Dropped is_available")

        conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS skills JSONB DEFAULT '[]'"))
        conn.commit()
        print("Added skills JSONB DEFAULT '[]'")

    print("Migration complete.")
