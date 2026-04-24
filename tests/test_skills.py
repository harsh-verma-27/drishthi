"""Integration tests for skill-based task resolution and schema migration integrity."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text
from app import create_app
from models import db, User

app = create_app()


def check(label, passed, detail=""):
    status = "PASS" if passed else "FAIL"
    print(f"  [{status}] {label}" + (f" -- {detail}" if detail else ""))
    return passed


def run():
    all_passed = True

    print("\n=== Verify database schema structure ===")
    with app.app_context():
        with db.engine.connect() as conn:
            cols = {
                row[0]
                for row in conn.execute(text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'users'"
                ))
            }
        all_passed &= check("is_available column removed", 'is_available' not in cols,
                            f"columns: {cols}")
        all_passed &= check("skills column present", 'skills' in cols,
                            f"columns: {cols}")

    print("\n=== Verify profile API shape ===")
    client = app.test_client()
    with client.session_transaction() as sess:
        sess['user_id'] = 'VOL-001'
        sess['role']    = 'volunteer'

    r = client.get('/api/me')
    all_passed &= check("200 OK", r.status_code == 200)
    data = r.get_json()
    all_passed &= check("skills key present", 'skills' in data, str(list(data.keys())))
    all_passed &= check("skills is a list", isinstance(data['skills'], list),
                        str(type(data['skills'])))

    print("\n=== Verify skill-boosted task sorting ===")
    # Temporarily append skill to target volunteer metadata.
    with app.app_context():
        vol = User.query.get('VOL-001')
        original_skills = vol.skills or []

        # Locate existing contextual anomaly tag.
        from models import GridAnomaly, Survey
        anomaly = (
            GridAnomaly.query
            .join(Survey, GridAnomaly.survey_id == Survey.id)
            .filter(Survey.ngo_id == vol.ngo_id, GridAnomaly.status.in_(['pending', 'in_progress']))
            .first()
        )

    if anomaly:
        target_tag = anomaly.system_tag

        # Align volunteer skills to target.
        with app.app_context():
            vol = User.query.get('VOL-001')
            vol.skills = [target_tag]
            db.session.commit()

        r = client.get('/api/volunteer/tasks')
        all_passed &= check("tasks endpoint 200", r.status_code == 200)
        tasks = r.get_json()

        if tasks:
            # All tasks with target_tag should appear before tasks without it
            matched    = [i for i, t in enumerate(tasks) if t['system_tag'] == target_tag]
            unmatched  = [i for i, t in enumerate(tasks) if t['system_tag'] != target_tag]

            if matched and unmatched:
                skill_first = max(matched) < min(unmatched)
                all_passed &= check(
                    f"skill-matched tag '{target_tag}' ranks before unmatched",
                    skill_first,
                    f"matched positions: {matched}, unmatched positions: {unmatched}"
                )
            else:
                print(f"  (all tasks share tag '{target_tag}', ordering assertion skipped)")

        # Revert localized state modifications.
        with app.app_context():
            vol = User.query.get('VOL-001')
            vol.skills = original_skills
            db.session.commit()
    else:
        print("  (no anomalies found for NGO, skill ordering test skipped)")

    print("\n=== Verify unenhanced fallbacks (Z-score ordering) ===")
    with app.app_context():
        vol = User.query.get('VOL-001')
        vol.skills = []
        db.session.commit()

    r = client.get('/api/volunteer/tasks')
    tasks = r.get_json()
    if len(tasks) >= 2:
        scores = [t['z_score'] for t in tasks if t['z_score'] is not None]
        ordered = all(scores[i] >= scores[i+1] for i in range(len(scores)-1))
        all_passed &= check("no-skills fallback: z_score descending", ordered,
                            f"scores: {scores[:5]}")

    print(f"\n{'='*40}")
    print(f"Result: {'ALL TESTS PASSED' if all_passed else 'SOME TESTS FAILED'}")
    print('='*40)
    return all_passed


if __name__ == '__main__':
    ok = run()
    sys.exit(0 if ok else 1)
