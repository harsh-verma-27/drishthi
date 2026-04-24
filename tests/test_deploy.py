"""Tests for deployment endpoint authorization and state transition."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.helpers import create_test_app
from models import db, User, Survey
from utils.survey_templates import SURVEY_TEMPLATES

PASS = "[PASS]"
FAIL = "[FAIL]"

app = create_test_app()


def setup():
    with app.app_context():
        db.drop_all()
        db.create_all()

        admin1 = User(id="ngo_admin_001", name="NGO Admin", role="ngo_admin",
                      email="admin@ngo.org", ngo_id="ngo_001")
        admin1.set_password("admin123")

        admin2 = User(id="ngo2_admin", name="NGO2 Admin", role="ngo_admin",
                      email="admin@ngo2.org", ngo_id="ngo_002")
        admin2.set_password("admin456")

        db.session.add_all([admin1, admin2])
        db.session.commit()

        full_schema = SURVEY_TEMPLATES["comprehensive_demographic"]["schema"]
        schema = full_schema[:2]

        db.session.add_all([
            Survey(id=10, ngo_id="ngo_001", title="Deploy Test Survey",
                   objective="Test deploy.", schema=schema, status="pending"),
            Survey(id=11, ngo_id="ngo_002", title="Other NGO Survey",
                   objective="Cross-NGO test.", schema=schema, status="pending"),
        ])
        db.session.commit()


def run():
    results = []

    with app.test_client() as c:

        # Verify unauthenticated request rejection.
        res = c.patch('/api/surveys/10/deploy')
        ok = res.status_code == 401
        results.append(("Unauthenticated deploy blocked (401)", ok, res.status_code))

        # Login as ngo_001 admin
        login = c.post('/login',
                       data={'login_id': 'admin@ngo.org', 'password': 'admin123'},
                       follow_redirects=False)
        ok = login.status_code == 302
        results.append(("Admin login redirects (302)", ok, login.status_code))

        # Verify authorized deployment.
        res = c.patch('/api/surveys/10/deploy')
        data = res.get_json()
        ok = res.status_code == 200 and data.get('status') == 'active'
        results.append(("Deploy own pending survey (200, active)", ok, f"{res.status_code} {data}"))

        # Verify redundant deployment rejection.
        res = c.patch('/api/surveys/10/deploy')
        ok = res.status_code == 400
        results.append(("Re-deploy active survey rejected (400)", ok, res.status_code))

        # Verify cross-tenant isolation.
        res = c.patch('/api/surveys/11/deploy')
        ok = res.status_code == 403
        results.append(("Deploy other NGO survey forbidden (403)", ok, res.status_code))

    # Verify persistent state integrity.
    with app.app_context():
        s = Survey.query.get(10)
        ok = s is not None and s.status == 'active'
        results.append(("Survey 10 status in DB is 'active'", ok, s.status if s else "not found"))

        s11 = Survey.query.get(11)
        ok = s11 is not None and s11.status == 'pending'
        results.append(("Survey 11 status in DB unchanged (still pending)", ok, s11.status if s11 else "not found"))

    return results


if __name__ == '__main__':
    print("Setting up test data...")
    setup()

    print("\n=== DEPLOY ENDPOINT TESTS ===")
    results = run()

    all_passed = True
    for description, passed, detail in results:
        tag = PASS if passed else FAIL
        print(f"  {tag} {description} (got: {detail})")
        if not passed:
            all_passed = False

    print()
    if all_passed:
        print("All tests passed.")
    else:
        print("SOME TESTS FAILED.")
        sys.exit(1)
