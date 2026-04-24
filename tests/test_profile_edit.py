"""Validate profile modification API integrity."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from models import db, User

app = create_app()


def check(label, passed, detail=""):
    status = "PASS" if passed else "FAIL"
    print(f"  [{status}] {label}" + (f" -- {detail}" if detail else ""))
    return passed


def run():
    all_passed = True


    print("\n=== PATCH /api/me — unauthenticated ===")
    anon = app.test_client()
    r = anon.patch('/api/me', json={'skills': ['water_issues']})
    all_passed &= check("unauthenticated -> 401", r.status_code == 401,
                        f"got {r.status_code}")


    client = app.test_client()
    with client.session_transaction() as sess:
        sess['user_id'] = 'VOL-001'
        sess['role']    = 'volunteer'

    # Preserve initial state for restoration.
    with app.app_context():
        original_skills = User.query.get('VOL-001').skills or []

    print("\n=== PATCH /api/me — valid skills ===")
    r = client.patch('/api/me', json={'skills': ['water_issues', 'medical_issues']})
    all_passed &= check("200 OK", r.status_code == 200, f"got {r.status_code}")
    data = r.get_json()
    all_passed &= check("skills updated in response",
                        set(data.get('skills', [])) == {'water_issues', 'medical_issues'},
                        str(data.get('skills')))
    all_passed &= check("response has all fields",
                        all(k in data for k in ('id', 'name', 'role', 'ngo_id', 'skills')),
                        str(list(data.keys())))

    # Validate database persistence.
    with app.app_context():
        u = User.query.get('VOL-001')
        all_passed &= check("skills persisted in DB",
                            set(u.skills or []) == {'water_issues', 'medical_issues'},
                            str(u.skills))

    print("\n=== PATCH /api/me — clear skills ===")
    r = client.patch('/api/me', json={'skills': []})
    all_passed &= check("200 OK", r.status_code == 200, f"got {r.status_code}")
    all_passed &= check("skills cleared", r.get_json().get('skills') == [], str(r.get_json().get('skills')))

    print("\n=== PATCH /api/me — invalid skill tag ===")
    r = client.patch('/api/me', json={'skills': ['water_issues', 'flying']})
    all_passed &= check("invalid tag -> 400", r.status_code == 400, f"got {r.status_code}")

    print("\n=== PATCH /api/me — non-array skills ===")
    r = client.patch('/api/me', json={'skills': 'water_issues'})
    all_passed &= check("non-array -> 400", r.status_code == 400, f"got {r.status_code}")

    print("\n=== GET /api/me reflects saved skills ===")
    client.patch('/api/me', json={'skills': ['education_issues']})
    r = client.get('/api/me')
    all_passed &= check("GET returns updated skills",
                        r.get_json().get('skills') == ['education_issues'],
                        str(r.get_json().get('skills')))


    client.patch('/api/me', json={'skills': original_skills})

    print(f"\n{'='*40}")
    print(f"Result: {'ALL TESTS PASSED' if all_passed else 'SOME TESTS FAILED'}")
    print('='*40)
    return all_passed


if __name__ == '__main__':
    ok = run()
    sys.exit(0 if ok else 1)
