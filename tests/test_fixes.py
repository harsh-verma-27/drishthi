"""
Tests for three targeted fixes:
  1.1  /api/volunteer/tasks ordered by z_score DESC NULLS LAST
  1.2  PATCH /api/surveys/<survey_id>/anomalies/hex/<hex_id>/status scoped to survey_id
  1.3  GET /api/surveys requires auth and returns only the caller's NGO surveys
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from models import db, Survey, GridAnomaly

app = create_app()


def check(label, passed, detail=""):
    status = "PASS" if passed else "FAIL"
    print(f"  [{status}] {label}" + (f" -- {detail}" if detail else ""))
    return passed


def run():
    all_passed = True
    client = app.test_client()

    # Setup volunteer user session.
    with client.session_transaction() as sess:
        sess['user_id'] = 'VOL-001'
        sess['role']    = 'volunteer'
        sess['ngo_id']  = 'ngo_001'

    # Test task ordering by z_score descending with nulls last.
    r = client.get('/api/volunteer/tasks')
    all_passed &= check("GET /api/volunteer/tasks 200", r.status_code == 200)
    tasks = r.get_json()
    all_passed &= check("returns list", isinstance(tasks, list))

    if len(tasks) >= 2:
        scores = [t['z_score'] for t in tasks]
        # Ensure correct sequencing.
        non_null = [s for s in scores if s is not None]
        null_after_non_null = all(
            scores.index(None) > scores.index(s)
            for s in non_null
        ) if None in scores else True
        ordered = all(non_null[i] >= non_null[i+1] for i in range(len(non_null)-1))
        all_passed &= check("non-null z_scores descending", ordered,
                            f"scores: {non_null[:5]}")
        all_passed &= check("nulls after non-nulls", null_after_non_null)
    else:
        print(f"  (only {len(tasks)} task(s) returned, ordering test skipped)")

    # Verify scoped patch operations.
    with app.app_context():
        # Retrieve pending anomaly.
        anomaly = GridAnomaly.query.filter_by(status='pending').first()

    if anomaly:
        survey_id = anomaly.survey_id
        hex_id    = anomaly.hex_id

        # Verify successful patch with correct properties.
        r = client.patch(
            f'/api/surveys/{survey_id}/anomalies/hex/{hex_id}/status',
            json={'status': 'in_progress'}
        )
        all_passed &= check("correct survey_id -> 200", r.status_code == 200,
                            f"got {r.status_code}")
        data = r.get_json()
        all_passed &= check("response contains survey_id", data.get('survey_id') == survey_id)

        # Verify 404 response for invalid survey IDs.
        wrong_survey_id = survey_id + 9999
        r2 = client.patch(
            f'/api/surveys/{wrong_survey_id}/anomalies/hex/{hex_id}/status',
            json={'status': 'resolved'}
        )
        all_passed &= check("wrong survey_id -> 404", r2.status_code == 404,
                            f"got {r2.status_code}")

        # Confirm isolated state mutations.
        with app.app_context():
            target = GridAnomaly.query.get(anomaly.id)
            all_passed &= check("target anomaly status updated",
                                target.status == 'in_progress',
                                f"got '{target.status}'")

        # Maintain system state equilibrium.
        client.patch(
            f'/api/surveys/{survey_id}/anomalies/hex/{hex_id}/status',
            json={'status': 'pending'}
        )
    else:
        print("  (no pending anomaly found in DB, PATCH test skipped)")

    # Ensure strict organizational boundaries.
    admin_client = app.test_client()

    # Verify HTTP 401 unauthenticated behaviour.
    r = admin_client.get('/api/surveys')
    all_passed &= check("unauthenticated -> 401", r.status_code == 401,
                        f"got {r.status_code}")

    # Instantiate active NGO session.
    with admin_client.session_transaction() as sess:
        sess['user_id'] = 'ngo_admin_001'
        sess['role']    = 'ngo_admin'
        sess['ngo_id']  = 'ngo_001'

    r = admin_client.get('/api/surveys')
    all_passed &= check("authenticated ngo_001 -> 200", r.status_code == 200,
                        f"got {r.status_code}")
    surveys = r.get_json()
    all_passed &= check("returns list", isinstance(surveys, list))

    with app.app_context():
        ngo_001_ids = {s.id for s in Survey.query.filter_by(ngo_id='ngo_001').all()}
        ngo_002_ids = {s.id for s in Survey.query.filter_by(ngo_id='ngo_002').all()}

    returned_ids = {s['id'] for s in surveys}
    leaked = returned_ids & ngo_002_ids
    all_passed &= check("no ngo_002 surveys leaked", len(leaked) == 0,
                        f"leaked IDs: {leaked}")
    all_passed &= check("all ngo_001 surveys present",
                        ngo_001_ids.issubset(returned_ids),
                        f"missing: {ngo_001_ids - returned_ids}")

    # Validating symmetric boundary isolation.
    ngo2_client = app.test_client()
    with ngo2_client.session_transaction() as sess:
        sess['user_id'] = 'fake_ngo2_admin'
        sess['role']    = 'ngo_admin'
        sess['ngo_id']  = 'ngo_002'

    r = ngo2_client.get('/api/surveys')
    all_passed &= check("ngo_002 session -> 200", r.status_code == 200,
                        f"got {r.status_code}")
    surveys2 = r.get_json()
    returned2 = {s['id'] for s in surveys2}
    cross_leak = returned2 & ngo_001_ids
    all_passed &= check("ngo_002 cannot see ngo_001 surveys", len(cross_leak) == 0,
                        f"leaked IDs: {cross_leak}")

    print(f"\n{'='*40}")
    print(f"Result: {'ALL TESTS PASSED' if all_passed else 'SOME TESTS FAILED'}")
    print('='*40)
    return all_passed


if __name__ == '__main__':
    ok = run()
    sys.exit(0 if ok else 1)
