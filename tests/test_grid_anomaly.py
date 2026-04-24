"""Validate spatial indexing and anomaly data persistence."""
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from tests.helpers import create_test_app
from models import db, User, Survey, SurveyResponse, GridAnomaly
from utils.survey_templates import SURVEY_TEMPLATES
from geoalchemy2.elements import WKTElement
from services.spatial_engine import generate_anomaly_sitrep
import random
import h3
import json

app = create_test_app()

with app.app_context():
    # Initialize isolated testing environment.
    db.drop_all()
    db.create_all()

    # Establish temporary user context.
    user_id = "user_test"
    u = User(id=user_id, name="Test Scout", role="volunteer")
    u.set_password("test_pass")
    db.session.add(u)

    # Instantiate testing survey framework.
    full_schema = SURVEY_TEMPLATES.get("comprehensive_demographic")["schema"]
    schema_health_water = [q for q in full_schema if q["id"].startswith("q1") or q["id"].startswith("q4")]

    survey = Survey(
        id=1, ngo_id="ngo_test", title="Test Health & Water",
        objective="Test anomaly pipeline.", schema=schema_health_water, status='completed'
    )
    db.session.add(survey)
    db.session.commit()

    # Inject heterogeneous response distribution.
    base_lat, base_lng = 25.7500, 85.2500

    for i in range(75):
        lat = base_lat + random.uniform(-0.1, 0.1)
        lng = base_lng + random.uniform(-0.1, 0.1)
        while ((lat - base_lat)**2 + (lng - base_lng)**2)**0.5 < 0.01:
            lat = base_lat + random.uniform(-0.1, 0.1)
            lng = base_lng + random.uniform(-0.1, 0.1)
        answers = {"q4_infra_gateway": False, "q1_health_gateway": False}
        point_geom = WKTElement(f'POINT({lng} {lat})', srid=4326)
        hex_id = h3.latlng_to_cell(float(lat), float(lng), 8)
        db.session.add(SurveyResponse(survey_id=1, volunteer_id=user_id, location=point_geom, answers=answers, hex_id=hex_id))

    for i in range(25):
        lat = base_lat + random.uniform(-0.005, 0.005)
        lng = base_lng + random.uniform(-0.005, 0.005)
        answers = {
            "q4_infra_gateway": True, "q4a_worst_utility": "Contaminated / No Drinking Water",
            "q4b_water_source": "Untreated natural source (river/pond)",
            "q1_health_gateway": True, "q1a_symptoms": "Waterborne (Diarrhea/GI issues)",
            "q1b_clinic_access": "Clinic too far / No transport"
        }
        point_geom = WKTElement(f'POINT({lng} {lat})', srid=4326)
        hex_id = h3.latlng_to_cell(float(lat), float(lng), 8)
        db.session.add(SurveyResponse(survey_id=1, volunteer_id=user_id, location=point_geom, answers=answers, hex_id=hex_id))

    db.session.commit()
    print(f"Seeded 100 responses for survey 1.\n")

    # Execute core spatial aggregation sequences.
    print("=" * 60)
    print("RUNNING SPATIAL ENGINE...")
    print("=" * 60)
    dense_payload = generate_anomaly_sitrep(1)
    print("\n--- Dense Payload (AI Context) ---")
    print(dense_payload)

    # Validate successful data persistence.
    print("=" * 60)
    print("VERIFYING GRID ANOMALY RECORDS...")
    print("=" * 60)
    anomalies = GridAnomaly.query.filter_by(survey_id=1).all()
    print(f"\nTotal GridAnomaly rows committed: {len(anomalies)}")

    if len(anomalies) == 0:
        print("\n[FAIL] No GridAnomaly records found! Write phase did not commit.")
    else:
        print("\n[PASS] GridAnomaly records found in database.\n")
        for a in anomalies:
            d = a.to_dict()
            print(f"  Hex: {d['hex_id']}")
            print(f"  Tag: {d['system_tag']}")
            print(f"  Z-Score: {d['z_score']}")
            evidence = d['evidence_payload']
            print(f"  Evidence ({len(evidence)} entries):")
            for e in evidence[:3]:  # Show first 3
                print(f"    - {e}")
            if len(evidence) > 3:
                print(f"    ... and {len(evidence) - 3} more")
            print()

    # Assert execution idempotency.
    print("=" * 60)
    print("VERIFYING IDEMPOTENCY (re-run should not double records)...")
    print("=" * 60)
    generate_anomaly_sitrep(1)
    anomalies_after = GridAnomaly.query.filter_by(survey_id=1).all()
    
    if len(anomalies_after) == len(anomalies):
        print(f"\n[PASS] Idempotent -- {len(anomalies_after)} rows after re-run (same as before).")
    else:
        print(f"\n[FAIL] Not idempotent -- {len(anomalies)} before, {len(anomalies_after)} after re-run.")

    # Validate intelligence payload formation.
    print("\n" + "=" * 60)
    print("VERIFYING Q -> A FORMAT IN PAYLOAD...")
    print("=" * 60)
    if "Q: " in dense_payload and " -> A: " in dense_payload:
        print("\n[PASS] Dense payload contains 'Q: ... -> A: ...' format.")
    else:
        print("\n[FAIL] Dense payload missing 'Q: ... -> A: ...' format.")

    print("\n--- All checks complete. ---")
