"""Pre-populates database with fixture surveys for testing."""

from app import create_app
from models import db, User, Survey, Skill
from utils.survey_templates import SURVEY_TEMPLATES
from utils.tags import SYSTEM_TAGS
from geoalchemy2.elements import WKTElement

app = create_app()

# Setup geographic boundaries for seed data.

with app.app_context():
    print("Dropping and recreating all tables...")
    db.drop_all()
    db.create_all()

    # ── Users ──────────────────────────────────────────────────────────────────
    print("Creating users...")

    admin = User(
        id="ngo_admin_001", name="NGO-1",
        role="ngo_admin", email="admin@ngo.org", ngo_id="ngo_001"
    )
    admin.set_password("admin123")

    # Instantiate volunteer profile within testing radius.
    volunteer = User(
        id="VOL-22009FFB", name="Volunteer-1",
        role="volunteer", ngo_id="ngo_001",
        skills=["water_issues", "medical_issues", "economic_distress"],
        location=WKTElement("POINT(84.862 25.548)", srid=4326)
    )
    volunteer.set_password("volunteer123")

    # ── Skills ─────────────────────────────────────────────────────────────────
    skills = [Skill(name=t["name"], label=t["label"]) for t in SYSTEM_TAGS]
    db.session.add_all([admin, volunteer] + skills)
    db.session.commit()
    print("  Created: ngo_admin_001 (NGO-1) + VOL-22009FFB (Volunteer-1)")
    print(f"  Seeded {len(skills)} skills into Skill table")

    # ── Surveys ────────────────────────────────────────────────────────────────
    print("Creating surveys...")

    full_schema = SURVEY_TEMPLATES["comprehensive_demographic"]["schema"]
    schema_health_water = [q for q in full_schema
                           if q["id"].startswith("q1") or q["id"].startswith("q4")]
    schema_econ_infra   = [q for q in full_schema
                           if q["id"].startswith("q3") or q["id"].startswith("q4")]

    # Assign spatial anchors for survey logic.

    s1 = Survey(
        id=1, ngo_id="ngo_001",
        title="Health & Water Crisis Assessment",
        objective="Detect waterborne disease clusters and water contamination across Daniwan and Panapur villages.",
        schema=schema_health_water, status="pending", is_active=True,
        target_lat=25.522, target_lng=84.839, allowed_radius_meters=5000
    )

    s2 = Survey(
        id=2, ngo_id="ngo_001",
        title="Economic & Livelihood Stress Assessment",
        objective="Track agricultural income failure and infrastructure breakdown in Bihta and Aaher villages.",
        schema=schema_econ_infra, status="pending", is_active=True,
        target_lat=25.532, target_lng=84.851, allowed_radius_meters=5000
    )

    db.session.add_all([s1, s2])
    db.session.commit()

    # Synchronize database sequence for surveys.
    db.session.execute(db.text(
        "SELECT setval('surveys_id_seq', (SELECT MAX(id) FROM surveys))"
    ))
    db.session.commit()

    print("  Created: Survey 1 (Health & Water) + Survey 2 (Economic & Infrastructure)")
    print()
    print("=" * 60)
    print("SEED COMPLETE")
    print("=" * 60)
    print()
    print("Surveys : 2 pending (no responses yet)")
    print("NGO Admin: ngo_admin_001  /  admin123")
    print("Volunteer: VOL-22009FFB   /  volunteer123")
    print()
    print("Next steps:")
    print("  1. Log in as NGO admin (ngo_admin_001 / admin123)")
    print("  2. Select a survey -> Deploy it to make it active")
    print("  3. Have volunteers submit responses, then Finish -> Analyze")
