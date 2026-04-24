"""
Migration: create skills table and seed known skill tags.
Run once: venv/Scripts/python.exe migrate_add_skills_table.py
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv
load_dotenv()

from app import create_app
from models import db, Skill

SKILLS = [
    ("water_issues",          "Water Issues"),
    ("medical_issues",        "Medical / Health Issues"),
    ("education_issues",      "Education Issues"),
    ("economic_distress",     "Economic Distress"),
    ("infrastructure_issues", "Infrastructure Issues"),
    ("shelter_issues",        "Shelter / Housing Issues"),
]

app = create_app()
with app.app_context():
    db.create_all()          # creates the skills table if it doesn't exist
    existing = {s.name for s in Skill.query.all()}
    added = []
    for name, label in SKILLS:
        if name not in existing:
            db.session.add(Skill(name=name, label=label))
            added.append(name)
    db.session.commit()
    if added:
        print(f"Added {len(added)} skills: {', '.join(added)}")
    else:
        print("Skills table already up to date — nothing to add.")
