import json
import logging
import h3
import numpy as np
from datetime import datetime, timedelta
from models import db, Survey, SurveyResponse, GridAnomaly

logger = logging.getLogger(__name__)

def generate_anomaly_sitrep(survey_id):
    survey = Survey.query.get(survey_id)
    responses = SurveyResponse.query.filter_by(survey_id=survey_id, is_flagged=False).all()
    
    if not survey or not responses:
        return "No data available."

    # Purge prior computed anomalies to enforce idempotency.
    GridAnomaly.query.filter_by(survey_id=survey_id).delete()
    db.session.commit()
        
    schema = survey.schema
    
    # Compile mapping of AI rules and corresponding triggers.
    tag_rules = {}
    for q in schema:
        if "triggers_anomaly_on" in q and "system_tags" in q:
            tag_rules[q["id"]] = {
                "triggers_on": q["triggers_anomaly_on"],
                "tags": q["system_tags"],
                "type": q.get("type", "select"),
                "question_text": q.get("question", "Unknown Question")
            }

    # Execute spatial indexing and grouping of responses.
    hex_groups = {}
    for r in responses:
        if not r.hex_id:
            continue
        if r.hex_id not in hex_groups:
            hex_groups[r.hex_id] = []
        hex_groups[r.hex_id].append(r)
        
    # Compute issue frequencies per H3 hex cell.
    hex_tallies = {}
    
    for hex_id, group_responses in hex_groups.items():
        tallies = {}
        for r in group_responses:
            ans = r.answers
            for q_id, rule in tag_rules.items():
                val = ans.get(q_id)
                triggers_on = rule["triggers_on"]
                
                is_triggered = False
                if triggers_on == "ALL_OPTIONS":
                    if val is not None and val != "" and val is not False:
                        is_triggered = True
                else:
                    if val == triggers_on:
                        is_triggered = True
                        
                if is_triggered:
                    for tag in rule["tags"]:
                        tallies[tag] = tallies.get(tag, 0) + 1
                        
        hex_tallies[hex_id] = tallies

    # Execute statistical filters. Remove low-signal hexagons.
    valid_hexes = { h: rs for h, rs in hex_groups.items() if len(rs) >= 3 }
    valid_tallies = { h: hex_tallies[h] for h in valid_hexes }

    if not valid_hexes:
        return "Not enough data points per hexagon to generate statistically significant anomaly report."
        
    # Aggregate global issue presence.
    all_tags = set()
    for t in valid_tallies.values():
        for tag in t.keys():
            all_tags.add(tag)
            
    # Compute robust statistical baselines per anomaly tag.
    stats = {}
    for tag in all_tags:
        counts = [valid_tallies[h].get(tag, 0) for h in valid_hexes]
        stats[tag] = {
            "mean": np.mean(counts),
            "std": np.std(counts)
        }
        
    # Calculate Z-scores identifying statistically significant regional deviations.
    anomalous_hexagons_tags = {} 
    
    for hex_id, rs in valid_hexes.items():
        total_surveys = len(rs)
        local_tallies = valid_tallies[hex_id]
        flagged_tags = []
        
        for tag, count in local_tallies.items():
            if count == 0:
                continue
            
            mean = stats[tag]["mean"]
            std = stats[tag]["std"]
            
            is_anomalous = False
            if std == 0:
                # Handle zero-variance thresholds.
                if (count / total_surveys) > 0.40:
                    is_anomalous = True
            else:
                z_score = (count - mean) / std
                if z_score >= 1.0:
                    is_anomalous = True
                    
            if is_anomalous:
                current_z = round((count - mean) / std, 2) if std > 0 else "N/A"
                flagged_tags.append({"tag": tag, "z_score": current_z, "count": count})
                
        if flagged_tags:
            anomalous_hexagons_tags[hex_id] = flagged_tags
            
    # Formulate data payload and persist anomalies.
    if not anomalous_hexagons_tags:
        return "No significant anomalies completely localized to independent hexagons found."

    current_section = f"=== CURRENT INCIDENT REPORT (SURVEY ID: {survey_id}) ===\n\n"
    anomaly_records = []

    for hex_id, flagged_tags in anomalous_hexagons_tags.items():
        flagged_tag_names = { f["tag"] for f in flagged_tags }

        # Aggregate field evidence by tag.
        tag_evidence = { f["tag"]: [] for f in flagged_tags }

        for r in valid_hexes[hex_id]:
            ans = r.answers
            for q_id, rule in tag_rules.items():
                if any(t in flagged_tag_names for t in rule["tags"]):
                    val = ans.get(q_id)
                    triggers_on = rule["triggers_on"]

                    is_triggered = False
                    if triggers_on == "ALL_OPTIONS":
                        if val is not None and val != "" and val is not False:
                            is_triggered = True
                    else:
                        if val == triggers_on:
                            is_triggered = True

                    if is_triggered:
                        entry = f"Q: {rule['question_text']} -> A: {val}"
                        # Map evidence uniformly to relevant tags.
                        for tag in rule["tags"]:
                            if tag in tag_evidence and entry not in tag_evidence[tag]:
                                tag_evidence[tag].append(entry)

        # Format textual payload representation.
        total_surveys = len(valid_hexes[hex_id])
        tags_str = ", ".join([f"{f['tag']} (Z: {f['z_score']})" for f in flagged_tags])
        all_evidence = []
        for entries in tag_evidence.values():
            all_evidence.extend(entries)
        # Maintain sequential unicity of evidence.
        seen = set()
        unique_evidence = []
        for e in all_evidence:
            if e not in seen:
                seen.add(e)
                unique_evidence.append(e)
        specifics_str = " | ".join(unique_evidence)

        current_section += f"Hex {hex_id} (Total Surveys: {total_surveys})\n"
        current_section += f"-> Anomalous Tags: {tags_str}\n"
        current_section += f"-> Specific Triggers Extracted: {specifics_str}\n\n"

        # Generate database records for isolated issues.
        for f in flagged_tags:
            tag_name = f["tag"]
            z_val = None if f["z_score"] == "N/A" else float(f["z_score"])
            evidence_json = json.dumps(tag_evidence.get(tag_name, []))

            anomaly_records.append(GridAnomaly(
                survey_id=survey_id,
                hex_id=hex_id,
                system_tag=tag_name,
                z_score=z_val,
                evidence_payload=evidence_json
            ))

    # Finalize sequential database commit.
    if anomaly_records:
        db.session.add_all(anomaly_records)
        db.session.commit()

    # Traverse hex k-ring for historical geographical context.
    six_months_ago = datetime.now() - timedelta(days=180)
    all_neighbor_hexes = set()
    for hex_id in anomalous_hexagons_tags.keys():
        neighbor_cells = h3.grid_disk(hex_id, 3)
        all_neighbor_hexes.update(neighbor_cells)

    historical_anomalies = GridAnomaly.query.filter(
        GridAnomaly.hex_id.in_(all_neighbor_hexes),
        GridAnomaly.survey_id != survey_id,
        db.or_(
            GridAnomaly.created_at >= six_months_ago,
            GridAnomaly.status == 'pending'
        )
    ).all()

    # Assemble context payload extension.
    historical_section = "\n=== HISTORICAL CONTEXT (LAST 6 MONTHS) ===\n"
    if not historical_anomalies:
        historical_section += "No relevant spatial history found in the K-3 radius over the last 6 months."
    else:
        for h in historical_anomalies:
            try:
                evidence_data = json.loads(h.evidence_payload)
            except (json.JSONDecodeError, TypeError):
                logger.warning("Could not parse evidence_payload for GridAnomaly id=%s (survey=%s hex=%s) — skipping", h.id, h.survey_id, h.hex_id)
                evidence_data = []
            evidence_str = " | ".join(evidence_data)
            historical_section += f"Hex {h.hex_id} (Survey ID: {h.survey_id}): {h.system_tag} (Z: {h.z_score}) -> Evidence: {evidence_str}\n"

    return current_section + historical_section
