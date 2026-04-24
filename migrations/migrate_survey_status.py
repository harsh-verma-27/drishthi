"""
Migration: rename survey status 'completed' -> 'active'

Run once against the live database:
    venv/Scripts/python.exe migrate_survey_status.py
"""
import os
from dotenv import load_dotenv
load_dotenv()

from app import create_app
from models import db

app = create_app()

with app.app_context():
    result = db.session.execute(
        db.text("UPDATE surveys SET status = 'active' WHERE status = 'completed'")
    )
    db.session.commit()
    print(f"Migration complete. Rows updated: {result.rowcount}")
