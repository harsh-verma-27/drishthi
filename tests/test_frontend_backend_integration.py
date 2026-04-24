import sys
import os
import json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.helpers import create_test_app
from models import db, User, Survey, SurveyResponse
from werkzeug.security import generate_password_hash
from geoalchemy2.elements import WKTElement

app = create_test_app()

def setup_data():
    db.drop_all()
    db.create_all()
    # Create volunteer
    vol = User(id="VOL-001", name="Volunteer", role="volunteer")
    vol.set_password("1234")
    
    # Create an active survey
    survey = Survey(
        ngo_id="test_ngo",
        title="Test Survey",
        objective="To test the frontend connectivity",
        schema=[{"id": "q1", "type": "boolean", "question": "Are you testing?"}],
        status="completed",
        target_lat=10.0,
        target_lng=10.0,
        allowed_radius_meters=1000000  # Expand bounding radius to bypass spatial constraints.
    )
    db.session.add_all([vol, survey])
    db.session.commit()
    return survey.id

def test_volunteer_form_route_loads_with_id():
    with app.test_client() as client:
        # Step 1: Login
        client.post('/login', data={'login_id': 'VOL-001', 'password': '1234'})
        
        # Step 2: Access the dynamic volunteer_form route
        r = client.get('/volunteer-form/1')
        assert r.status_code == 200
        html = r.data.decode('utf-8')
        
        # Verify template injection of survey identifier.
        assert 'data-survey-id="1"' in html
        assert 'End Survey' in html
        assert 'Sync Offline' in html
    print("  [PASS] /volunteer-form/<id> renders with correct UI elements")

def test_survey_submit_via_session_and_accuracy():
    with app.app_context():
        sid = setup_data()
        
    with app.test_client() as client:
        # Login
        client.post('/login', data={'login_id': 'VOL-001', 'password': '1234'})
        
        # Submit compliant payload lacking volunteer_id but containing accuracy metrics.
        payload = {
            "answers": {"q1": True},
            "lat": 10.001,
            "lng": 10.001,
            "accuracy_meters": 12.5
        }
        
        r = client.post(f'/api/surveys/{sid}/submit', json=payload)
        
        assert r.status_code == 201, f"Failed: {r.json}"
        assert r.json.get("message") == "Survey and location secured successfully!"
        
        # Verify in DB
        with app.app_context():
            resp = SurveyResponse.query.filter_by(survey_id=sid).first()
            assert resp is not None
            assert resp.volunteer_id == 'VOL-001' # Verified extraction from session state.
            assert resp.accuracy_meters == 12.5 # Confirmed inclusion of spatial accuracy.
            assert resp.answers == {"q1": True}
            
    print("  [PASS] POST /api/surveys/<id>/submit securely processes lean frontend payload correctly")


if __name__ == '__main__':
    with app.app_context():
        setup_data()

    print("\n=== FRONTEND-BACKEND INTEGRATION TESTS ===")
    tests = [
        test_volunteer_form_route_loads_with_id,
        test_survey_submit_via_session_and_accuracy
    ]
    failed = 0
    for t in tests:
        try:
            t()
        except Exception as e:
            print(f"  [FAIL] {t.__name__}: {e}")
            failed += 1

    print(f"\n{'All integration tests passed.' if failed == 0 else f'{failed} test(s) failed.'}")
    print("=================\n")
