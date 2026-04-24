"""Validate volunteer backend integration."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from models import User

app = create_app()

def print_result(label, passed, detail=""):
    status = "PASS" if passed else "FAIL"
    print(f"  [{status}] {label}" + (f" — {detail}" if detail else ""))
    return passed


def run():
    all_passed = True

    with app.app_context():
        print("\n=== 1. User.ngo_id field ===")

        users = {u.id: u for u in User.query.all()}

        for uid, expected_ngo in [("VOL-001", "ngo_001"), ("user_123", "ngo_001"), ("ngo_admin_001", "ngo_001")]:
            u = users.get(uid)
            if u is None:
                ok = print_result(f"{uid} exists", False, "user not found in DB")
            else:
                ok = print_result(f"{uid}.ngo_id == '{expected_ngo}'", u.ngo_id == expected_ngo, f"got '{u.ngo_id}'")
            all_passed &= ok

        print("\n=== 2. GET /api/me ===")
        client = app.test_client()

        # Verify unauthenticated fallback.
        r = client.get('/api/me')
        ok = print_result("unauthenticated -> 401", r.status_code == 401, f"got {r.status_code}")
        all_passed &= ok

        # Validate authenticated execution.
        with client.session_transaction() as sess:
            sess['user_id'] = 'VOL-001'
            sess['role'] = 'volunteer'

        r = client.get('/api/me')
        ok = print_result("authenticated -> 200", r.status_code == 200, f"got {r.status_code}")
        all_passed &= ok

        if r.status_code == 200:
            data = r.get_json()
            ok = print_result("/api/me returns id", data.get('id') == 'VOL-001', f"got '{data.get('id')}'")
            all_passed &= ok
            ok = print_result("/api/me returns role", data.get('role') == 'volunteer', f"got '{data.get('role')}'")
            all_passed &= ok
            ok = print_result("/api/me returns ngo_id", data.get('ngo_id') == 'ngo_001', f"got '{data.get('ngo_id')}'")
            all_passed &= ok
            ok = print_result("/api/me returns name", bool(data.get('name')), f"got '{data.get('name')}'")
            all_passed &= ok

        print("\n=== 3. GET /api/volunteer/tasks ===")
        client2 = app.test_client()

        # Verify unauthenticated fallback for tasks endpoint.
        r = client2.get('/api/volunteer/tasks')
        ok = print_result("unauthenticated -> 401", r.status_code == 401, f"got {r.status_code}")
        all_passed &= ok

        # Establish compliant volunteer context.
        with client2.session_transaction() as sess:
            sess['user_id'] = 'VOL-001'
            sess['role'] = 'volunteer'

        r = client2.get('/api/volunteer/tasks')
        ok = print_result("authenticated -> 200", r.status_code == 200, f"got {r.status_code}")
        all_passed &= ok

        if r.status_code == 200:
            tasks = r.get_json()
            ok = print_result("returns a list", isinstance(tasks, list), f"type={type(tasks).__name__}")
            all_passed &= ok

            # Assert task payload state requirements.
            bad_status = [t for t in tasks if t.get('status') != 'in_progress']
            ok = print_result("all tasks are in_progress", len(bad_status) == 0,
                              f"{len(bad_status)} non-in_progress tasks returned")
            all_passed &= ok

            # Ensure compliance with dispatch constraints.
            missing_radius = [t for t in tasks if t.get('broadcast_radius_meters') is None]
            ok = print_result("all tasks have broadcast_radius_meters", len(missing_radius) == 0,
                              f"{len(missing_radius)} tasks missing radius")
            all_passed &= ok

            # Verify hex_center is present and valid
            missing_center = [t for t in tasks if not t.get('hex_center')]
            ok = print_result("all tasks have hex_center", len(missing_center) == 0,
                              f"{len(missing_center)} tasks missing hex_center")
            all_passed &= ok

            # Verify survey_title is populated
            missing_title = [t for t in tasks if not t.get('survey_title')]
            ok = print_result("all tasks have survey_title", len(missing_title) == 0,
                              f"{len(missing_title)} tasks missing survey_title")
            all_passed &= ok

            print(f"\n  (total tasks returned: {len(tasks)})")

    print(f"\n{'='*40}")
    print(f"Result: {'ALL TESTS PASSED' if all_passed else 'SOME TESTS FAILED'}")
    print('='*40)
    return all_passed


if __name__ == '__main__':
    ok = run()
    sys.exit(0 if ok else 1)
