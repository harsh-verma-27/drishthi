"""
Migration: Add hex_sitrep column to grid_anomalies table.
Run once: venv/Scripts/python.exe migrate_hex_sitrep.py
"""
import sys
import os
sys.path.append(os.path.abspath(os.path.dirname(__file__)))

from app import create_app
from models import db

app = create_app()

with app.app_context():
    with db.engine.connect() as conn:
        conn.execute(db.text(
            "ALTER TABLE grid_anomalies ADD COLUMN IF NOT EXISTS hex_sitrep TEXT"
        ))
        conn.commit()
    print("[OK] hex_sitrep column added to grid_anomalies (or already existed).")
