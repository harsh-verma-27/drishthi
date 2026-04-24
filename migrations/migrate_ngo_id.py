"""
Migration: add ngo_id to users table and seed existing rows.

Run once:
    python migrate_ngo_id.py
"""
from app import create_app
from models import db
from sqlalchemy import text

app = create_app()

with app.app_context():
    with db.engine.connect() as conn:
        # 1. Add column (safe if already exists)
        conn.execute(text("""
            ALTER TABLE users
            ADD COLUMN IF NOT EXISTS ngo_id VARCHAR(100)
        """))
        conn.commit()
        print("Column added (or already existed).")

        # 2. Assign existing volunteers + admin to ngo_001
        result = conn.execute(text("""
            UPDATE users
            SET ngo_id = 'ngo_001'
            WHERE id IN ('user_123', 'VOL-001', 'ngo_admin_001')
        """))
        conn.commit()
        print(f"Updated {result.rowcount} existing user(s) with ngo_id='ngo_001'.")

    # 3. Verify
    with db.engine.connect() as conn:
        rows = conn.execute(text("SELECT id, role, ngo_id FROM users ORDER BY id")).fetchall()
        print("\nCurrent users table:")
        for r in rows:
            print(f"  id={r[0]}  role={r[1]}  ngo_id={r[2]}")

    print("\nMigration complete.")
