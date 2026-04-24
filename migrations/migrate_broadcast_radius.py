"""
Migration: add broadcast_radius_meters column to grid_anomalies

Run once against the live database:
    venv/Scripts/python.exe migrate_broadcast_radius.py
"""
import os
from dotenv import load_dotenv
load_dotenv()

from app import create_app
from models import db

app = create_app()

with app.app_context():
    db.session.execute(db.text(
        "ALTER TABLE grid_anomalies ADD COLUMN IF NOT EXISTS broadcast_radius_meters INTEGER"
    ))
    db.session.commit()
    print("Migration complete: broadcast_radius_meters column added to grid_anomalies.")
