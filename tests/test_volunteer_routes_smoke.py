"""
Smoke test: volunteer dashboard page renders + all new API routes respond correctly.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app

app = create_app()

def check(label, passed, detail=""):
    status = "PASS" if passed else "FAIL"
    print(f"  [{status}] {label}" + (f" -- {detail}" if detail else ""))
    return passed


def run():
    all_passed = True
    client = app.test_client()

    print("\n=== /volunteer page ===")

    # Verify unauthenticated fallback.
    r = client.get('/volunteer', follow_redirects=False)
    all_passed &= check("unauthenticated -> redirect", r.status_code in (301, 302))

    # Establish authenticated session context.
    with client.session_transaction() as sess:
        sess['user_id'] = 'VOL-001'
        sess['role'] = 'volunteer'

    r = client.get('/volunteer')
    all_passed &= check("authenticated -> 200", r.status_code == 200, f"got {r.status_code}")
    html = r.data.decode()
    all_passed &= check("Alpine fieldApp() present", 'fieldApp()' in html)
    all_passed &= check("vol-map div present", 'id="vol-map"' in html)
    all_passed &= check("volunteer_dashboard.js linked", 'volunteer_dashboard.js' in html)
    all_passed &= check("Logout link present", '/logout' in html)
    all_passed &= check("Google Maps script tag present", 'maps.googleapis.com' in html)

    print("\n=== /api/me ===")
    r = client.get('/api/me')
    all_passed &= check("200 OK", r.status_code == 200)
    data = r.get_json()
    all_passed &= check("has id, name, role, ngo_id",
                        all(k in data for k in ('id', 'name', 'role', 'ngo_id')),
                        str(list(data.keys())))

    print("\n=== /api/volunteer/tasks ===")
    r = client.get('/api/volunteer/tasks')
    all_passed &= check("200 OK", r.status_code == 200)
    tasks = r.get_json()
    all_passed &= check("returns list", isinstance(tasks, list))
    if tasks:
        t = tasks[0]
        all_passed &= check("task has hex_center", 'hex_center' in t and t['hex_center'] is not None)
        all_passed &= check("task has survey_title", bool(t.get('survey_title')))
        all_passed &= check("task has system_tag", bool(t.get('system_tag')))
        all_passed &= check("task has status in_progress", t.get('status') == 'in_progress')
    print(f"  (tasks returned: {len(tasks)})")

    print(f"\n{'='*40}")
    print(f"Result: {'ALL TESTS PASSED' if all_passed else 'SOME TESTS FAILED'}")
    print('='*40)
    return all_passed


if __name__ == '__main__':
    ok = run()
    sys.exit(0 if ok else 1)
