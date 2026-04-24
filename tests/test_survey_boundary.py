"""Geospatial bounding testing for external collection validation."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
from tests.helpers import create_test_app
from models import db, User, Survey
from routes.surveys import haversine_distance_m
from utils.survey_templates import SURVEY_TEMPLATES

PASS = "[PASS]"
FAIL = "[FAIL]"

app = create_test_app()

# Populated by setup() — module-level so all tests can reference them
BOUNDED_SURVEY_ID = None
UNBOUNDED_SURVEY_ID = None


def setup():
    global BOUNDED_SURVEY_ID, UNBOUNDED_SURVEY_ID
    with app.app_context():
        db.drop_all()
        db.create_all()

        admin = User(id="ngo_admin_001", name="NGO Admin", role="ngo_admin",
                     email="admin@ngo.org", ngo_id="ngo_001")
        admin.set_password("admin123")

        vol = User(id="VOL-001", name="Field Vol", role="volunteer", ngo_id="ngo_001")
        vol.set_password("1234")

        db.session.add_all([admin, vol])
        db.session.commit()

        schema = SURVEY_TEMPLATES["comprehensive_demographic"]["schema"][:2]

        # Synchronize sequences to mitigate primary key violations.
        bounded = Survey(
            ngo_id="ngo_001", title="Bounded Survey", objective="Test boundary.",
            schema=schema, status="completed", is_active=True,
            target_lat=25.6, target_lng=85.1, allowed_radius_meters=10000
        )
        unbounded = Survey(
            ngo_id="ngo_001", title="Unbounded Survey", objective="No zone.",
            schema=schema, status="completed", is_active=True
        )
        db.session.add_all([bounded, unbounded])
        db.session.commit()

        BOUNDED_SURVEY_ID = bounded.id
        UNBOUNDED_SURVEY_ID = unbounded.id


# ─────────────────────────────────────────
# Unit: haversine_distance_m
# ─────────────────────────────────────────
def test_haversine_unit():
    # Validating zero displacement.
    d = haversine_distance_m(25.6, 85.1, 25.6, 85.1)
    assert d < 1, f"Expected ~0, got {d}"

    # Validate small scale metric translations.
    d = haversine_distance_m(25.6, 85.1, 25.7, 85.1)
    assert 10900 < d < 11300, f"Expected ~11100 m, got {d:.0f} m"

    # Validate continental scale offsets.
    d = haversine_distance_m(25.6, 85.1, 15.6, 85.1)
    assert 1_090_000 < d < 1_120_000, f"Expected ~1100 km, got {d/1000:.1f} km"

    print(f"{PASS} haversine_unit: same-point=0, 0.1-deg~11.1km, 10-deg~1100km")


# ─────────────────────────────────────────
# 3a: publish saves location fields
# ─────────────────────────────────────────
def test_publish_saves_location():
    schema = SURVEY_TEMPLATES["comprehensive_demographic"]["schema"][:4]
    with app.test_client() as c:
        c.post('/login', data={'login_id': 'admin@ngo.org', 'password': 'admin123'})

        res = c.post('/api/surveys/publish',
            content_type='application/json',
            data=json.dumps({
                'title': 'Location Test Survey',
                'objective': 'Testing 3a',
                'schema': schema,
                'target_lat': 25.6,
                'target_lng': 85.1,
                'allowed_radius_meters': 25000
            })
        )
        assert res.status_code == 201, f"Expected 201, got {res.status_code}: {res.get_json()}"
        sid = res.get_json()['survey_id']

    with app.app_context():
        s = Survey.query.get(sid)
        assert s.target_lat == 25.6,    f"target_lat not saved: {s.target_lat}"
        assert s.target_lng == 85.1,    f"target_lng not saved: {s.target_lng}"
        assert s.allowed_radius_meters == 25000, f"radius not saved: {s.allowed_radius_meters}"

    print(f"{PASS} publish_saves_location: target_lat, target_lng, allowed_radius_meters all persisted")


def test_publish_defaults_radius():
    """Assert default radius boundaries during deployment."""
    schema = SURVEY_TEMPLATES["comprehensive_demographic"]["schema"][:4]
    with app.test_client() as c:
        c.post('/login', data={'login_id': 'admin@ngo.org', 'password': 'admin123'})
        res = c.post('/api/surveys/publish',
            content_type='application/json',
            data=json.dumps({'title': 'Default Radius Survey', 'objective': 'Test', 'schema': schema})
        )
        assert res.status_code == 201
        sid = res.get_json()['survey_id']

    with app.app_context():
        s = Survey.query.get(sid)
        assert s.allowed_radius_meters == 10000, f"Expected default 10000, got {s.allowed_radius_meters}"

    print(f"{PASS} publish_defaults_radius: omitted radius defaults to 10000 m")


# ─────────────────────────────────────────
# 3b: submission boundary gate
# ─────────────────────────────────────────
def test_submit_inside_zone():
    """Validate authorized submission within internal parameter limits."""
    payload = {'answers': {'q1_health_gateway': False}, 'lat': 25.6, 'lng': 85.1}
    with app.test_client() as c:
        c.post('/login', data={'login_id': 'VOL-001', 'password': '1234'})
        res = c.post(f'/api/surveys/{BOUNDED_SURVEY_ID}/submit',
                     content_type='application/json', data=json.dumps(payload))
    assert res.status_code == 201, f"Expected 201, got {res.status_code}: {res.get_json()}"
    print(f"{PASS} submit_inside_zone: accepted (201)")


def test_submit_outside_zone():
    """Validate hard constraint triggers via boundary crossing."""
    payload = {'answers': {'q1_health_gateway': False}, 'lat': 15.6, 'lng': 85.1}
    with app.test_client() as c:
        c.post('/login', data={'login_id': 'VOL-001', 'password': '1234'})
        res = c.post(f'/api/surveys/{BOUNDED_SURVEY_ID}/submit',
                     content_type='application/json', data=json.dumps(payload))
    data = res.get_json()
    assert res.status_code == 403, f"Expected 403, got {res.status_code}: {data}"
    assert 'km' in data.get('error', ''), f"Expected km distance in error, got: {data}"
    print(f"{PASS} submit_outside_zone: rejected (403) — {data['error']}")


def test_submit_on_boundary_edge():
    """Verify floating precision checks close to edge values."""
    payload = {'answers': {'q1_health_gateway': False}, 'lat': 25.689, 'lng': 85.1}
    with app.test_client() as c:
        c.post('/login', data={'login_id': 'VOL-001', 'password': '1234'})
        res = c.post(f'/api/surveys/{BOUNDED_SURVEY_ID}/submit',
                     content_type='application/json', data=json.dumps(payload))
    assert res.status_code == 201, f"Expected 201 (just inside), got {res.status_code}: {res.get_json()}"
    print(f"{PASS} submit_on_boundary_edge: accepted at ~9.9 km (limit 10 km)")


def test_submit_no_zone_configured():
    """Confirm null condition spatial parameters are passively permitted."""
    payload = {'answers': {'q1_health_gateway': False}, 'lat': 15.6, 'lng': 85.1}
    with app.test_client() as c:
        c.post('/login', data={'login_id': 'VOL-001', 'password': '1234'})
        res = c.post(f'/api/surveys/{UNBOUNDED_SURVEY_ID}/submit',
                     content_type='application/json', data=json.dumps(payload))
    assert res.status_code == 201, f"Expected 201 (no zone), got {res.status_code}: {res.get_json()}"
    print(f"{PASS} submit_no_zone: no location configured, any GPS accepted (201)")


if __name__ == '__main__':
    print("Setting up test data...")
    setup()

    print("\n=== UNIT: haversine ===")
    test_haversine_unit()

    print("\n=== 3a: publish saves location ===")
    test_publish_saves_location()
    test_publish_defaults_radius()

    print("\n=== 3b: submission boundary ===")
    test_submit_inside_zone()
    test_submit_outside_zone()
    test_submit_on_boundary_edge()
    test_submit_no_zone_configured()

    print("\nAll tests passed.")
