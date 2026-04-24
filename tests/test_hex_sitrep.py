"""Validate spatial intelligence extraction and database synchronization."""
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import random
import h3
from geoalchemy2.elements import WKTElement

from tests.helpers import create_test_app
from models import db, User, Survey, SurveyResponse, GridAnomaly
from utils.survey_templates import SURVEY_TEMPLATES
from services.spatial_engine import generate_anomaly_sitrep
from routes.surveys import parse_hex_sitreps

PASS = "[PASS]"
FAIL = "[FAIL]"


# ─────────────────────────────────────────
# Isolated Parsing Tests
# ─────────────────────────────────────────

def test_parse_basic():
    sitrep = """
## Root Cause
Water contamination is the primary driver.

### Urgent Triage Needs
Hex 8a2a1072b59ffff:
- Deploy water purification tablets
- Send medical team for diarrhea cases

Hex 8a2a1072b58ffff:
- Dispatch infrastructure team
- Inspect borehole pump
"""
    result = parse_hex_sitreps(sitrep)
    assert '8a2a1072b59ffff' in result, "Should find first hex"
    assert '8a2a1072b58ffff' in result, "Should find second hex"
    assert 'water purification' in result['8a2a1072b59ffff'], "Should contain bullet text"
    assert 'infrastructure' in result['8a2a1072b58ffff'], "Should contain second hex bullets"
    print(f"{PASS} parse_basic: extracted {len(result)} hex(es)")


def test_parse_no_section():
    sitrep = "No urgent triage section present here."
    result = parse_hex_sitreps(sitrep)
    assert result == {}, "Should return empty dict when section is absent"
    print(f"{PASS} parse_no_section: returns empty dict")


def test_parse_empty_string():
    result = parse_hex_sitreps("")
    assert result == {}, "Should return empty dict for empty string"
    result2 = parse_hex_sitreps(None)
    assert result2 == {}, "Should return empty dict for None"
    print(f"{PASS} parse_empty: handles empty/None input")


def test_parse_multiple_hexes():
    hexes = ['8a2a1072b59ffff', '8a2a1072b58ffff', '8a2a1072b57ffff']
    bullets = ['- Deploy water team', '- Send food aid', '- Repair roads']
    section_lines = "\n".join(
        f"Hex {h}:\n{b}\n" for h, b in zip(hexes, bullets)
    )
    sitrep = f"### Urgent Triage Needs\n{section_lines}"
    result = parse_hex_sitreps(sitrep)
    assert len(result) == 3, f"Expected 3 hexes, got {len(result)}"
    for h, b in zip(hexes, bullets):
        assert h in result
        assert b.strip('- ').strip() in result[h]
    print(f"{PASS} parse_multiple_hexes: all {len(result)} hexes found")


def test_parse_bullets_preserved():
    sitrep = """### Urgent Triage Needs
Hex 8a2a1072b59ffff:
- First action item
- Second action item
- Third action item

Hex 8a2a1072b58ffff:
- Only action
"""
    result = parse_hex_sitreps(sitrep)
    text = result.get('8a2a1072b59ffff', '')
    assert '- First action item' in text
    assert '- Second action item' in text
    assert '- Third action item' in text
    print(f"{PASS} parse_bullets_preserved: multi-bullet content intact")


# ─────────────────────────────────────────
# Database Integration Tests
# ─────────────────────────────────────────

def setup_survey(survey_id=99):
    """Populate fixture survey with forced anomaly data."""
    db.drop_all()
    db.create_all()

    u = User(id="user_sitrep_test", name="SitRep Tester", role="volunteer")
    u.set_password("test_pass")
    db.session.add(u)

    full_schema = SURVEY_TEMPLATES.get("comprehensive_demographic")["schema"]
    schema = [q for q in full_schema if q["id"].startswith("q1") or q["id"].startswith("q4")]

    survey = Survey(
        id=survey_id, ngo_id="ngo_test", title="SitRep Test Survey",
        objective="Test hex_sitrep backfill.", schema=schema, status='completed'
    )
    db.session.add(survey)
    db.session.commit()

    base_lat, base_lng = 25.7500, 85.2500

    # Distribute baseline unanomalous responses.
    for _ in range(60):
        lat = base_lat + random.uniform(-0.12, 0.12)
        lng = base_lng + random.uniform(-0.12, 0.12)
        while ((lat - base_lat)**2 + (lng - base_lng)**2)**0.5 < 0.015:
            lat = base_lat + random.uniform(-0.12, 0.12)
            lng = base_lng + random.uniform(-0.12, 0.12)
        answers = {"q4_infra_gateway": False, "q1_health_gateway": False}
        hex_id = h3.latlng_to_cell(float(lat), float(lng), 8)
        db.session.add(SurveyResponse(
            survey_id=survey_id, volunteer_id="user_sitrep_test",
            location=WKTElement(f'POINT({lng} {lat})', srid=4326),
            answers=answers, hex_id=hex_id
        ))

    # Inject concentrated anomaly cluster.
    for _ in range(30):
        lat = base_lat + random.uniform(-0.004, 0.004)
        lng = base_lng + random.uniform(-0.004, 0.004)
        answers = {
            "q4_infra_gateway": True, "q4a_worst_utility": "Contaminated / No Drinking Water",
            "q4b_water_source": "Untreated natural source (river/pond)",
            "q1_health_gateway": True, "q1a_symptoms": "Waterborne (Diarrhea/GI issues)",
            "q1b_clinic_access": "Clinic too far / No transport"
        }
        hex_id = h3.latlng_to_cell(float(lat), float(lng), 8)
        db.session.add(SurveyResponse(
            survey_id=survey_id, volunteer_id="user_sitrep_test",
            location=WKTElement(f'POINT({lng} {lat})', srid=4326),
            answers=answers, hex_id=hex_id
        ))

    db.session.commit()
    return survey_id


def test_db_backfill(survey_id=99):
    """Verify spatial engine anomaly generation and SitRep synchronization."""
    generate_anomaly_sitrep(survey_id)

    anomalies = GridAnomaly.query.filter_by(survey_id=survey_id).all()
    if not anomalies:
        print(f"{FAIL} db_backfill: no GridAnomaly rows found — hotspot seeding may need adjustment")
        return

    # Select target anchor and synthesize mock intelligence report.
    target_hex = anomalies[0].hex_id
    mock_sitrep = f"""
## Root Cause
Water contamination clustered in hex {target_hex}.

### Urgent Triage Needs
Hex {target_hex}:
- Deploy ORS packets immediately
- Arrange clean water trucking
- Medical screening for diarrhea
"""

    # Emulate backfill sequence from standard execution flow.
    hex_sitreps = parse_hex_sitreps(mock_sitrep)
    assert target_hex in hex_sitreps, f"Parser should find hex {target_hex}"

    for hid, sitrep_text in hex_sitreps.items():
        GridAnomaly.query.filter_by(survey_id=survey_id, hex_id=hid).update(
            {'hex_sitrep': sitrep_text}
        )
    db.session.commit()

    # Validate database state transition.
    updated = GridAnomaly.query.filter_by(survey_id=survey_id, hex_id=target_hex).all()
    for row in updated:
        assert row.hex_sitrep is not None, "hex_sitrep should not be None after backfill"
        assert 'ORS' in row.hex_sitrep, "hex_sitrep should contain expected bullet text"
        d = row.to_dict()
        assert 'hex_sitrep' in d, "to_dict() must include hex_sitrep"
        assert d['hex_sitrep'] is not None

    print(f"{PASS} db_backfill: {len(updated)} row(s) for hex {target_hex} have hex_sitrep set")


def test_db_idempotent(survey_id=99):
    """Assert backfill idempotency and update behaviors."""
    target_hex = GridAnomaly.query.filter_by(survey_id=survey_id).first()
    if not target_hex:
        print(f"{FAIL} db_idempotent: no anomaly rows to test")
        return
    hid = target_hex.hex_id

    updated_sitrep = f"""### Urgent Triage Needs
Hex {hid}:
- UPDATED: new triage instructions
"""
    hex_sitreps = parse_hex_sitreps(updated_sitrep)
    for hid2, sitrep_text in hex_sitreps.items():
        GridAnomaly.query.filter_by(survey_id=survey_id, hex_id=hid2).update(
            {'hex_sitrep': sitrep_text}
        )
    db.session.commit()

    rows = GridAnomaly.query.filter_by(survey_id=survey_id, hex_id=hid).all()
    for row in rows:
        assert 'UPDATED' in row.hex_sitrep, "hex_sitrep should contain updated text"

    print(f"{PASS} db_idempotent: hex_sitrep overwritten correctly on re-run")


def test_db_no_sitrep_remains_null(survey_id=99):
    """Ensure unmodified hex records retain prior states."""
    anomalies = GridAnomaly.query.filter_by(survey_id=survey_id).all()
    if len(anomalies) < 2:
        print(f"[SKIP] db_no_sitrep_null: need at least 2 anomaly hexes")
        return

    hexes = list({a.hex_id for a in anomalies})
    if len(hexes) < 2:
        print(f"[SKIP] db_no_sitrep_null: only 1 unique hex, need 2")
        return

    # Restrict report to partial update.
    mentioned_hex = hexes[0]
    unmentioned_hex = hexes[1]

    # Normalize prior states.
    GridAnomaly.query.filter_by(survey_id=survey_id).update({'hex_sitrep': None})
    db.session.commit()

    sitrep = f"""### Urgent Triage Needs
Hex {mentioned_hex}:
- Action for mentioned hex only
"""
    hex_sitreps = parse_hex_sitreps(sitrep)
    for hid, sitrep_text in hex_sitreps.items():
        GridAnomaly.query.filter_by(survey_id=survey_id, hex_id=hid).update(
            {'hex_sitrep': sitrep_text}
        )
    db.session.commit()

    mentioned_rows = GridAnomaly.query.filter_by(survey_id=survey_id, hex_id=mentioned_hex).all()
    unmentioned_rows = GridAnomaly.query.filter_by(survey_id=survey_id, hex_id=unmentioned_hex).all()

    for row in mentioned_rows:
        assert row.hex_sitrep is not None, "Mentioned hex should have sitrep"
    for row in unmentioned_rows:
        assert row.hex_sitrep is None, "Unmentioned hex should remain None"

    print(f"{PASS} db_no_sitrep_null: unmentioned hex stays NULL, mentioned hex is populated")


# ─────────────────────────────────────────
# Runner
# ─────────────────────────────────────────

if __name__ == '__main__':
    print("=" * 60)
    print("UNIT TESTS (no DB)")
    print("=" * 60)
    test_parse_basic()
    test_parse_no_section()
    test_parse_empty_string()
    test_parse_multiple_hexes()
    test_parse_bullets_preserved()

    print()
    print("=" * 60)
    print("INTEGRATION TESTS (DB)")
    print("=" * 60)
    app = create_test_app()
    with app.app_context():
        survey_id = setup_survey(99)
        print(f"Seeded survey {survey_id} with 90 responses.\n")
        test_db_backfill(survey_id)
        test_db_idempotent(survey_id)
        test_db_no_sitrep_remains_null(survey_id)

    print()
    print("--- All checks complete. ---")
