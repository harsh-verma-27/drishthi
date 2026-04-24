"""Authentication integration tests."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.helpers import create_test_app
from models import db, User

app = create_test_app()

def setup_users():
    db.drop_all()
    db.create_all()
    admin = User(id="ngo_admin_001", name="NGO Admin", role="ngo_admin", email="admin@ngo.org")
    admin.set_password("admin123")
    vol = User(id="VOL-001", name="Field Volunteer One", role="volunteer")
    vol.set_password("1234")
    db.session.add_all([admin, vol])
    db.session.commit()


def test_ngo_admin_login():
    with app.test_client() as client:
        r = client.post('/login', data={'login_id': 'admin@ngo.org', 'password': 'admin123'}, follow_redirects=False)
        assert r.status_code == 302, f"Expected redirect, got {r.status_code}"
        assert r.location.endswith('/ngo') or '/ngo' in r.location, f"Bad redirect: {r.location}"
        with client.session_transaction() as sess:
            assert sess['role'] == 'ngo_admin'
            assert sess['user_id'] == 'ngo_admin_001'
    print("  [PASS] NGO admin login")


def test_volunteer_login():
    with app.test_client() as client:
        r = client.post('/login', data={'login_id': 'VOL-001', 'password': '1234'}, follow_redirects=False)
        assert r.status_code == 302, f"Expected redirect, got {r.status_code}"
        assert '/volunteer' in r.location, f"Bad redirect: {r.location}"
        with client.session_transaction() as sess:
            assert sess['role'] == 'volunteer'
            assert sess['user_id'] == 'VOL-001'
    print("  [PASS] Volunteer login")


def test_wrong_password():
    with app.test_client() as client:
        r = client.post('/login', data={'login_id': 'admin@ngo.org', 'password': 'wrong'}, follow_redirects=False)
        assert r.status_code == 200, f"Expected 200 (re-render), got {r.status_code}"
        assert b'Invalid credentials' in r.data
        with client.session_transaction() as sess:
            assert 'role' not in sess
    print("  [PASS] Wrong password rejected")


def test_wrong_volunteer_id():
    with app.test_client() as client:
        r = client.post('/login', data={'login_id': 'VOL-999', 'password': '1234'}, follow_redirects=False)
        assert r.status_code == 200
        assert b'Invalid credentials' in r.data
    print("  [PASS] Non-existent volunteer ID rejected")


def test_logout():
    with app.test_client() as client:
        client.post('/login', data={'login_id': 'admin@ngo.org', 'password': 'admin123'})
        r = client.get('/logout', follow_redirects=False)
        assert r.status_code == 302
        assert '/login' in r.location
        with client.session_transaction() as sess:
            assert 'role' not in sess
    print("  [PASS] Logout clears session")


def test_dashboard_blocks_unauthenticated():
    with app.test_client() as client:
        r = client.get('/ngo', follow_redirects=False)
        assert r.status_code == 302
        assert '/login' in r.location
    print("  [PASS] Dashboard blocks unauthenticated access")


def test_volunteer_route_blocks_unauthenticated():
    with app.test_client() as client:
        r = client.get('/volunteer', follow_redirects=False)
        assert r.status_code == 302
        assert '/login' in r.location
    print("  [PASS] Volunteer route blocks unauthenticated access")


def test_volunteer_route_blocks_ngo_admin():
    with app.test_client() as client:
        client.post('/login', data={'login_id': 'admin@ngo.org', 'password': 'admin123'})
        r = client.get('/volunteer', follow_redirects=False)
        assert r.status_code == 302
        assert '/login' in r.location
    print("  [PASS] Volunteer route blocks NGO admin")


def test_dashboard_blocks_volunteer():
    with app.test_client() as client:
        client.post('/login', data={'login_id': 'VOL-001', 'password': '1234'})
        r = client.get('/ngo', follow_redirects=False)
        assert r.status_code == 302
        assert '/login' in r.location
    print("  [PASS] Dashboard blocks volunteer")


if __name__ == '__main__':
    with app.app_context():
        setup_users()

    print("\n=== AUTH TESTS ===")
    tests = [
        test_ngo_admin_login,
        test_volunteer_login,
        test_wrong_password,
        test_wrong_volunteer_id,
        test_logout,
        test_dashboard_blocks_unauthenticated,
        test_volunteer_route_blocks_unauthenticated,
        test_volunteer_route_blocks_ngo_admin,
        test_dashboard_blocks_volunteer,
    ]
    failed = 0
    for t in tests:
        try:
            t()
        except Exception as e:
            print(f"  [FAIL] {t.__name__}: {e}")
            failed += 1

    print(f"\n{'All tests passed.' if failed == 0 else f'{failed} test(s) failed.'}")
    print("=================\n")
