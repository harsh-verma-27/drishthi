import math
import h3
from datetime import datetime, timezone
from flask import Blueprint, jsonify, request, session
from models import db, User, Survey, GridAnomaly
from utils.tags import SYSTEM_TAG_NAMES_SET

volunteer_bp = Blueprint('volunteer', __name__)


@volunteer_bp.route('/api/me', methods=['GET'])
def me():
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "Not authenticated"}), 401

    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": "User not found"}), 404

    return jsonify({
        "id": user.id,
        "name": user.name,
        "role": user.role,
        "ngo_id": user.ngo_id,
        "skills": user.skills or []
    }), 200


VALID_SKILLS = SYSTEM_TAG_NAMES_SET


@volunteer_bp.route('/api/me', methods=['PATCH'])
def update_me():
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "Not authenticated"}), 401

    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": "User not found"}), 404

    data = request.get_json(silent=True) or {}

    if 'skills' in data:
        skills = data['skills']
        if not isinstance(skills, list):
            return jsonify({"error": "skills must be an array"}), 400
        invalid = [s for s in skills if s not in VALID_SKILLS]
        if invalid:
            return jsonify({"error": f"Invalid skill tags: {invalid}"}), 400
        user.skills = skills

    db.session.commit()
    return jsonify({
        "id": user.id,
        "name": user.name,
        "role": user.role,
        "ngo_id": user.ngo_id,
        "skills": user.skills or []
    }), 200


def _haversine_m(lat1, lng1, lat2, lng2):
    """Calculate geographic distance (in meters) between coordinates."""
    R = 6_371_000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return R * 2 * math.asin(math.sqrt(a))


@volunteer_bp.route('/api/volunteer/tasks', methods=['GET'])
def volunteer_tasks():
    """Retrieve actionable GIS tasks and assigned surveys for the authenticated volunteer."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "Not authenticated"}), 401

    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": "User not found"}), 404

    skills = user.skills or []

    # Obtain volunteer geographic coordinates.
    vol_lat = vol_lng = None
    if user.location is not None:
        try:
            from shapely import wkb
            pt = wkb.loads(bytes(user.location.data))
            vol_lat, vol_lng = pt.y, pt.x
        except Exception:
            pass

    # Query active tasks matching volunteer skillsets.
    query = GridAnomaly.query.filter(
        GridAnomaly.status == 'in_progress',
        GridAnomaly.broadcast_radius_meters.isnot(None),
    )
    if skills:
        query = query.filter(GridAnomaly.system_tag.in_(skills))

    candidates = query.order_by(GridAnomaly.z_score.desc()).all()

    # Filter tasks by broadcast radius constraints.
    result = []
    survey_ids_needed = set()

    for a in candidates:
        try:
            hex_lat, hex_lng = h3.cell_to_latlng(a.hex_id)
        except Exception:
            continue

        if vol_lat is not None:
            dist = _haversine_m(vol_lat, vol_lng, hex_lat, hex_lng)
            if dist > a.broadcast_radius_meters:
                continue

        d = a.to_dict()
        d["hex_center"] = {"lat": hex_lat, "lng": hex_lng}
        result.append(d)
        survey_ids_needed.add(a.survey_id)

    # Append survey titles to tasks.
    if survey_ids_needed:
        survey_map = {
            s.id: s.title
            for s in Survey.query.filter(Survey.id.in_(survey_ids_needed)).all()
        }
        for d in result:
            d["survey_title"] = survey_map.get(d["survey_id"], f"Survey {d['survey_id']}")

    # Attach resolving volunteer details to completed tasks.
    resolver_ids = {d["volunteer_resolved_by"] for d in result if d.get("volunteer_resolved_by")}
    if resolver_ids:
        resolver_map = {u.id: u.name for u in User.query.filter(User.id.in_(resolver_ids)).all()}
        for d in result:
            d["volunteer_resolved_name"] = resolver_map.get(d["volunteer_resolved_by"]) if d["volunteer_resolved_by"] else None
    else:
        for d in result:
            d["volunteer_resolved_name"] = None

    return jsonify(result), 200


@volunteer_bp.route('/api/volunteer/tasks/hex/<hex_id>/complete', methods=['POST'])
def complete_volunteer_task(hex_id):
    """Log completion of task by volunteer while preserving NGO administrative authority."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "Not authenticated"}), 401

    user = User.query.get(user_id)
    if not user or user.role != 'volunteer':
        return jsonify({"error": "Volunteer access only"}), 403

    now = datetime.now(timezone.utc)
    skills = user.skills or []
    query = GridAnomaly.query.filter(
        GridAnomaly.hex_id == hex_id,
        GridAnomaly.status == 'in_progress',
        GridAnomaly.system_tag.in_(skills) if skills else db.false()
    )
    updated = query.update({
        'volunteer_resolved_by': user_id,
        'volunteer_resolved_at': now
    })

    if updated == 0:
        return jsonify({"error": "No active tasks found for this hex"}), 404

    db.session.commit()
    return jsonify({
        "updated": updated,
        "hex_id": hex_id,
        "volunteer_resolved_by": user_id,
        "volunteer_resolved_name": user.name,
        "volunteer_resolved_at": now.isoformat()
    }), 200
