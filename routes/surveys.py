import os
import re
import json
import math
import logging
import h3
from datetime import datetime, timezone

logger = logging.getLogger(__name__)
from flask import Blueprint, request, jsonify, render_template, session
from models import db, Survey, SurveyResponse, GridAnomaly
from geoalchemy2.elements import WKTElement
import shapely.wkb
from routes.ai_engine import analyze_region_with_gemini, get_last_gemini_error
from services.spatial_engine import generate_anomaly_sitrep
from extensions import limiter
from utils.tags import SYSTEM_TAGS_PROMPT_LIST


def parse_hex_sitreps(ai_sitrep):
    """Extract per-hex triage action items from the AI SitRep."""
    hex_sitreps = {}
    if not ai_sitrep:
        return hex_sitreps

    # Extract the 'Urgent Triage Needs' section.
    section_match = re.search(
        r'###\s*Urgent Triage Needs\s*\n(.*?)(?:\n###|\Z)',
        ai_sitrep,
        re.DOTALL
    )
    if not section_match:
        logger.warning("parse_hex_sitreps: '### Urgent Triage Needs' section not found in Gemini response — hex_sitrep backfill skipped")
        return hex_sitreps

    section_text = section_match.group(1)

    # Parse individual hex ID blocks and their corresponding items.
    blocks = re.findall(
        r'Hex\s+([0-9a-f]{10,16}):\s*\n((?:[ \t]*-[^\n]+\n?)+)',
        section_text,
        re.IGNORECASE
    )
    if not blocks:
        logger.warning("parse_hex_sitreps: section found but no hex blocks matched — Gemini may have deviated from the expected format")

    for hex_id, bullets in blocks:
        hex_sitreps[hex_id] = bullets.strip()

    return hex_sitreps

surveys_bp = Blueprint('surveys', __name__)


def haversine_distance_m(lat1, lng1, lat2, lng2):
    """Calculate the great-circle distance (in meters) between two coordinates."""
    R = 6_371_000  # Earth radius in metres
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return R * 2 * math.asin(math.sqrt(a))

# Render the volunteer survey form interface.
@surveys_bp.route('/volunteer-form/<int:survey_id>')
def volunteer_form(survey_id):
    return render_template('volunteer_form.html', survey_id=survey_id)

# Retrieve schema and metadata for a specific survey.
@surveys_bp.route('/api/surveys/<int:survey_id>', methods=['GET'])
def get_survey(survey_id):
    survey = Survey.query.get(survey_id)
    if not survey:
        return jsonify({"error": "Survey not found"}), 404
    
    return jsonify(survey.to_dict()), 200

# Retrieve all surveys assigned to the authenticated NGO.
@surveys_bp.route('/api/surveys', methods=['GET'])
def list_surveys():
    ngo_id = session.get('ngo_id')
    if not ngo_id:
        return jsonify({"error": "Not authenticated"}), 401
    surveys = Survey.query.filter_by(ngo_id=ngo_id).order_by(Survey.id).all()
    return jsonify([{
        "id": s.id,
        "title": s.title,
        "status": s.status,
        "objective": s.objective,
        "target_lat": s.target_lat,
        "target_lng": s.target_lng,
        "allowed_radius_meters": s.allowed_radius_meters,
        "last_analysis_text": s.last_analysis_text,
        "last_analyzed_at": s.last_analyzed_at.isoformat() if s.last_analyzed_at else None
    } for s in surveys]), 200

# Process and store a completed survey submission.
@surveys_bp.route('/api/surveys/<int:survey_id>/submit', methods=['POST'])
def submit_response(survey_id):
    volunteer_id = session.get('user_id')
    if not volunteer_id:
        return jsonify({"error": "Not authenticated"}), 401

    data = request.get_json()
    answers = data.get('answers')
    lat = data.get('lat')
    lng = data.get('lng')
    accuracy_meters = data.get('accuracy_meters')

    if None in (answers, lat, lng):
        return jsonify({"error": "Missing required fields (answers, lat, lng)"}), 400

    survey = Survey.query.get(survey_id)
    if not survey:
        return jsonify({"error": "Survey not found"}), 404

    if survey.status == 'finished':
        return jsonify({"error": "This survey has ended.", "survey_ended": True}), 410

    # Enforce geographic coverage boundary based on the permitted radius.
    if survey.target_lat is not None and survey.target_lng is not None and survey.allowed_radius_meters:
        distance_m = haversine_distance_m(float(lat), float(lng), survey.target_lat, survey.target_lng)
        if distance_m > survey.allowed_radius_meters:
            km_away = round(distance_m / 1000, 1)
            km_limit = round(survey.allowed_radius_meters / 1000, 1)
            return jsonify({
                "error": f"Submission rejected: you are {km_away} km from the survey zone (limit: {km_limit} km)."
            }), 403

    try:
        hex_id = h3.latlng_to_cell(float(lat), float(lng), 8)
        point_geom = WKTElement(f'POINT({lng} {lat})', srid=4326)

        new_response = SurveyResponse(
            survey_id=survey_id,
            volunteer_id=volunteer_id,
            location=point_geom,
            answers=answers,
            hex_id=hex_id,
            accuracy_meters=accuracy_meters
        )

        db.session.add(new_response)
        db.session.commit()

        return jsonify({"message": "Survey and location secured successfully!"}), 201

    except Exception as e:
        db.session.rollback()
        print(f"Database error: {e}")
        return jsonify({"error": "Failed to save survey to database"}), 500
    
@surveys_bp.route('/api/surveys/auto-tag', methods=['POST'])
def auto_tag_schema():
    data = request.get_json()
    if not data:
        return jsonify({"error": "No schema data provided"}), 400
        
    prompt = f"""
    You are an expert data ontologist. Read the provided JSON array of survey questions.
    Return the EXACT SAME JSON array, but add two new keys to every question object:
    1. "system_tags": An array of strings. Choose ONLY from: [{SYSTEM_TAGS_PROMPT_LIST}].
    2. "triggers_anomaly_on": The exact answer value that indicates a negative community condition or crisis. If boolean, use true/false. If select, strictly use one of the provided options.
CRITICAL RULES:
    - Do not modify existing "id", "type", "question", "options", or "show_if" keys.
    - For primary questions: "triggers_anomaly_on" MUST be the exact answer value (e.g., true, false, or a specific dropdown string) that indicates a crisis.
    - For sub-questions (ANY question containing a "show_if" key): Set "triggers_anomaly_on" strictly to the string "ALL_OPTIONS". Assign the most appropriate "system_tags" based on the options.
    - Output ONLY raw, valid JSON. No markdown formatting blocks or pleasantries.
    """
    prompt_payload = prompt + "\n" + json.dumps(data)
    
    response_text = analyze_region_with_gemini(prompt_payload)
    if not response_text:
        return jsonify({"error": "AI failed to respond or encountered an error"}), 500
        
    try:
        cleaned_text = response_text.strip()
        if cleaned_text.startswith("```json"):
            cleaned_text = cleaned_text[7:]
        elif cleaned_text.startswith("```"):
            cleaned_text = cleaned_text[3:]
        if cleaned_text.endswith("```"):
            cleaned_text = cleaned_text[:-3]
        cleaned_text = cleaned_text.strip()
            
        enriched_schema = json.loads(cleaned_text)
        return jsonify(enriched_schema), 200
    except json.JSONDecodeError as e:
        return jsonify({"error": f"AI hallucinated bad JSON: {str(e)}"}), 500

@surveys_bp.route('/api/surveys/publish', methods=['POST'])
@limiter.limit("1 per minute")
def publish_survey():
    data = request.get_json()
    if not data or 'schema' not in data:
        return jsonify({"error": "No schema data provided"}), 400

    ngo_id = session.get('ngo_id') or data.get('ngo_id', 'default_ngo')
    title = data.get('title', 'Untitled Survey')
    objective = data.get('objective', 'No objective provided')
    schema = data.get('schema')
    target_lat = data.get('target_lat')
    target_lng = data.get('target_lng')
    allowed_radius_meters = data.get('allowed_radius_meters', 2000)

    # Enforce minimum question count.
    if not isinstance(schema, list) or len(schema) < 4:
        return jsonify({"error": "Survey must have at least 4 questions before it can be published."}), 400

    # Enrich schema with AI-generated tags and anomaly thresholds.
    prompt = f"""
    You are an expert data ontologist. Read the provided JSON array of NGO survey questions.
    Return the EXACT SAME JSON array, but add two new keys to every question object:
    1. "system_tags": An array of strings. Choose ONLY from: [{SYSTEM_TAGS_PROMPT_LIST}].
    2. "triggers_anomaly_on": The exact answer value that indicates a negative community condition or crisis. If boolean, use true/false. If select, strictly use one of the provided options.

    CRITICAL RULES:
    - Do not modify existing "id", "type", "question", "options", or "show_if" keys.
    - For primary questions: "triggers_anomaly_on" MUST be the exact answer value mapping to a crisis.
    - For sub-questions (ANY question containing a "show_if" key): Set "triggers_anomaly_on" strictly to the string "ALL_OPTIONS". Assign the most appropriate "system_tags" based on the options.
    - Output ONLY a raw, valid JSON array. No markdown blocks, no wrapper object, no pleasantries.
    """
    prompt_payload = prompt + "\n" + json.dumps(schema)

    response_text = analyze_region_with_gemini(prompt_payload)
    if not response_text:
        return jsonify({"error": "AI tagging failed to respond"}), 500

    try:
        cleaned_text = response_text.strip()
        if cleaned_text.startswith("```json"):
            cleaned_text = cleaned_text[7:]
        elif cleaned_text.startswith("```"):
            cleaned_text = cleaned_text[3:]
        if cleaned_text.endswith("```"):
            cleaned_text = cleaned_text[:-3]
        cleaned_text = cleaned_text.strip()

        tagged_schema = json.loads(cleaned_text)
        if not isinstance(tagged_schema, list):
            return jsonify({"error": "AI returned unexpected structure — expected a JSON array."}), 500

        new_survey = Survey(
            ngo_id=ngo_id,
            title=title,
            objective=objective,
            schema=tagged_schema,
            status='pending',
            target_lat=target_lat,
            target_lng=target_lng,
            allowed_radius_meters=allowed_radius_meters
        )
        db.session.add(new_survey)
        db.session.commit()

        return jsonify({
            "message": "Survey published as pending.",
            "survey_id": new_survey.id,
            "schema": tagged_schema
        }), 201

    except json.JSONDecodeError as e:
        return jsonify({"error": f"AI returned malformed JSON: {str(e)}"}), 500


@surveys_bp.route('/api/surveys/<int:survey_id>/map-data', methods=['GET'])
def get_map_data(survey_id):
    responses = SurveyResponse.query.filter_by(survey_id=survey_id).all()
    points = []
    
    for r in responses:
        from shapely import wkb
        point = wkb.loads(bytes(r.location.data))
        points.append({"lat": point.y, "lng": point.x})
        
    return jsonify(points), 200

# Serve the NGO dashboard interface.
@surveys_bp.route('/dashboard')
def ngo_dashboard():
    google_maps_api_key = os.getenv('GOOGLE_MAPS_API_KEY')
    return render_template('ngo_dashboard.html', GOOGLE_MAPS_API_KEY=google_maps_api_key)
    
@surveys_bp.route('/api/anomalies', methods=['GET'])
def get_all_anomalies():
    anomalies = GridAnomaly.query.order_by(GridAnomaly.created_at.desc()).all()
    result = []
    for a in anomalies:
        try:
            lat, lng = h3.cell_to_latlng(a.hex_id)
            hex_center = {"lat": lat, "lng": lng}
        except Exception:
            hex_center = None
        d = a.to_dict()
        d["hex_center"] = hex_center
        result.append(d)

    # Attach resolving volunteer name to anomaly records.
    resolver_ids = {d["volunteer_resolved_by"] for d in result if d.get("volunteer_resolved_by")}
    if resolver_ids:
        from models import User
        resolver_map = {u.id: u.name for u in User.query.filter(User.id.in_(resolver_ids)).all()}
        for d in result:
            d["volunteer_resolved_name"] = resolver_map.get(d["volunteer_resolved_by"]) if d["volunteer_resolved_by"] else None
    else:
        for d in result:
            d["volunteer_resolved_name"] = None

    return jsonify(result), 200


@surveys_bp.route('/api/anomalies/hex/<hex_id>/status', methods=['PATCH'])
def update_hex_status_global(hex_id):
    """
    Update status for anomalies within a specific hex.
    Requires NGO admin privileges and broadcast radius for dispatching.
    """
    if session.get('role') != 'ngo_admin':
        return jsonify({"error": "NGO admin access required."}), 403

    data = request.get_json()
    if not data:
        return jsonify({"error": "No data provided"}), 400

    status = data.get('status')
    if status not in ('pending', 'in_progress', 'resolved'):
        return jsonify({"error": "Invalid status. Must be: pending, in_progress, or resolved"}), 400

    # Filter anomaly updates by specific tags.
    tags = data.get('tags')  # list of system_tag strings, or None for all

    query = GridAnomaly.query.filter_by(hex_id=hex_id)
    if tags:
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            return jsonify({"error": "'tags' must be a list of strings"}), 400
        query = query.filter(GridAnomaly.system_tag.in_(tags))

    if status == 'in_progress':
        radius = data.get('broadcast_radius_meters')
        if radius is None:
            return jsonify({"error": "broadcast_radius_meters is required when dispatching."}), 400
        try:
            radius = int(radius)
            if not (100 <= radius <= 5000):
                raise ValueError
        except (ValueError, TypeError):
            return jsonify({"error": "broadcast_radius_meters must be an integer between 100 and 5000."}), 400

        update_vals = {'status': status, 'broadcast_radius_meters': radius}

        dispatch_message = data.get('dispatch_message', '').strip() or None
        if dispatch_message:
            update_vals['dispatch_message'] = dispatch_message

        updated = query.update(update_vals)
    else:
        updated = query.update({'status': status})

    if updated == 0:
        return jsonify({"error": "No matching anomalies found for this hex"}), 404
    db.session.commit()
    return jsonify({"updated": updated, "hex_id": hex_id, "status": status}), 200


@surveys_bp.route('/api/surveys/<int:survey_id>/deploy', methods=['PATCH'])
def deploy_survey(survey_id):
    """Activate a pending survey for data collection."""
    ngo_id = session.get('ngo_id')
    if not ngo_id:
        return jsonify({"error": "Not authenticated"}), 401

    survey = Survey.query.get(survey_id)
    if not survey:
        return jsonify({"error": "Survey not found"}), 404
    if survey.ngo_id != ngo_id:
        return jsonify({"error": "Forbidden"}), 403
    if survey.status != 'pending':
        return jsonify({"error": f"Survey is already '{survey.status}', only pending surveys can be deployed"}), 400

    survey.status = 'active'
    db.session.commit()
    return jsonify({"message": "Survey deployed successfully", "survey_id": survey.id, "status": "active"}), 200


@surveys_bp.route('/api/surveys/<int:survey_id>/anomalies/hex/<hex_id>/status', methods=['PATCH'])
def update_hex_status(survey_id, hex_id):
    """Update anomaly status for tasks."""
    if not session.get('user_id'):
        return jsonify({"error": "Not authenticated"}), 401

    data = request.get_json()
    if not data:
        return jsonify({"error": "No data provided"}), 400
    status = data.get('status')
    if status not in ('pending', 'in_progress', 'resolved'):
        return jsonify({"error": "Invalid status. Must be: pending, in_progress, or resolved"}), 400

    # Restrict status updates to NGO admins.
    if session.get('role') != 'ngo_admin':
        return jsonify({"error": "Only NGO admins can change task status."}), 403

    updated = GridAnomaly.query.filter_by(survey_id=survey_id, hex_id=hex_id).update({'status': status})
    if updated == 0:
        return jsonify({"error": "No anomalies found for this hex in this survey"}), 404
    db.session.commit()
    return jsonify({"updated": updated, "survey_id": survey_id, "hex_id": hex_id, "status": status}), 200


@surveys_bp.route('/api/surveys/<int:survey_id>/finish', methods=['PATCH'])
def finish_survey(survey_id):
    """Terminate an active survey and generate AI insights."""
    if not session.get('user_id'):
        return jsonify({"error": "Not authenticated"}), 401
    if session.get('role') != 'ngo_admin':
        return jsonify({"error": "Only NGO admins can finish a survey."}), 403
    ngo_id = session.get('ngo_id')
    if not ngo_id:
        return jsonify({"error": "Not authenticated"}), 401

    survey = Survey.query.get(survey_id)
    if not survey:
        return jsonify({"error": "Survey not found"}), 404
    if survey.ngo_id != ngo_id:
        return jsonify({"error": "Forbidden"}), 403
    if survey.status != 'active':
        return jsonify({"error": f"Only active surveys can be finished (current status: '{survey.status}')."}), 400

    # Prevent further submissions.
    survey.status = 'finished'
    db.session.commit()

    return jsonify({
        "message": "Survey finished. Click Analyze to generate the situation report.",
        "survey_id": survey_id,
        "status": "finished"
    }), 200


@surveys_bp.route('/api/surveys/<int:survey_id>/analyze', methods=['GET', 'POST'])
def analyze_survey(survey_id):
    """Execute spatial analysis and generate AI report."""
    survey = Survey.query.get(survey_id)
    if not survey:
        return jsonify({"error": "Survey not found."}), 404
        
    latest_response = SurveyResponse.query.filter_by(survey_id=survey_id).order_by(SurveyResponse.created_at.desc()).first()
    
    # Return cached analysis if available.
    if latest_response and survey.last_analyzed_at and survey.last_analyzed_at > latest_response.created_at:
        return jsonify({
            "message": "Analysis Complete (Cached)",
            "ai_sitrep": survey.last_analysis_text
        }), 200

    # Execute spatial analysis and persist spatial findings.
    dense_payload = generate_anomaly_sitrep(survey_id)

    if "No data available" in dense_payload or "Not enough data" in dense_payload or "No significant anomalies" in dense_payload:
        return jsonify({"message": dense_payload}), 200

    # Request narrative analysis from AI.
    prompt_payload = dense_payload + "\n" + """
    INSTRUCTIONS:
    1. Briefly identify the primary root cause across the clustered anomalous hexagons based on co-occurring tags and extracted triggers. Keep this section concise.
    2. Briefly explain the socio-economic domino effect occurring in these hotspots.
    3. Cross-reference the current incident data against the historical context provided. Note any recurring patterns, escalating trends, or new crisis categories that did not appear in prior surveys.
    4. You MUST include a section titled '### Urgent Triage Needs'. Group ALL action items strictly by Hex ID. Do not group by action type. Each hex gets its own block. Synthesize current and historical data to produce a specific dispatch list per hex.

    The '### Urgent Triage Needs' section MUST follow this exact format with no variation:
    ### Urgent Triage Needs
    Hex <hex_id>:
    - <action item>
    - <action item>

    Hex <hex_id>:
    - <action item>

    Rules: Do not merge hexes. Do not add sub-headers. Do not add any text between hex blocks. Use the exact H3 hex ID string as shown in the data above. Format the rest of your response using markdown bullet points. Do not use pleasantries.
    """

    ai_sitrep = analyze_region_with_gemini(prompt_payload)

    if not ai_sitrep:
        # Handle AI unavailability by returning a retryable state.
        gemini_err = get_last_gemini_error() or "Unknown error"
        return jsonify({
            "error": "Gemini unavailable — spatial analysis saved. Click Analyze to retry.",
            "gemini_error": gemini_err,
            "spatial_done": True
        }), 503

    # Cache the AI report and populate per-hex triage data.
    survey.last_analysis_text = ai_sitrep
    survey.last_analyzed_at = datetime.now(timezone.utc)

    hex_sitreps = parse_hex_sitreps(ai_sitrep)
    for hex_id, sitrep_text in hex_sitreps.items():
        GridAnomaly.query.filter_by(survey_id=survey_id, hex_id=hex_id).update(
            {'hex_sitrep': sitrep_text}
        )

    db.session.commit()

    return jsonify({
        "message": "Analysis Complete",
        "ai_sitrep": ai_sitrep
    }), 200