import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from app import create_app
from services.spatial_engine import generate_anomaly_sitrep
from models import Survey, SurveyResponse
import numpy as np

app = create_app()
with app.app_context():
    survey = Survey.query.get(1)
    responses = SurveyResponse.query.filter_by(survey_id=1).all()

    schema = survey.schema
    tag_rules = {}
    for q in schema:
        if "triggers_anomaly_on" in q and "system_tags" in q:
            tag_rules[q["id"]] = {
                "triggers_on": q["triggers_anomaly_on"],
                "tags": q["system_tags"],
                "type": q.get("type", "select")
            }
    hex_groups = {}
    for r in responses:
        if not r.hex_id: continue
        if r.hex_id not in hex_groups: hex_groups[r.hex_id] = []
        hex_groups[r.hex_id].append(r)
        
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
    valid_hexes = { h: rs for h, rs in hex_groups.items() if len(rs) >= 3 }
    valid_tallies = { h: hex_tallies[h] for h in valid_hexes }
    print("Valid Hexes Count:", len(valid_hexes))
    for h, cnt in valid_hexes.items():
        print(f"Hex {h} has {len(cnt)} responses")
        print(f"Tallies: {valid_tallies[h]}")
    all_tags = set()
    for t in valid_tallies.values():
        for tag in t.keys():
            all_tags.add(tag)
    stats = {}
    for tag in all_tags:
        counts = [valid_tallies[h].get(tag, 0) for h in valid_hexes]
        stats[tag] = { "mean": np.mean(counts), "std": np.std(counts) }
    print("Stats:", stats)
