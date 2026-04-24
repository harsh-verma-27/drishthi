"""Pre-flight validation: ensure seeded answer keys match schema question IDs."""
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from utils.survey_templates import SURVEY_TEMPLATES

s = SURVEY_TEMPLATES['comprehensive_demographic']['schema']

# Extract subsets for schema validation.
hw   = [q for q in s if q['id'].startswith('q1') or q['id'].startswith('q4')]  # Survey 1
econ = [q for q in s if q['id'].startswith('q3') or q['id'].startswith('q4')]  # Survey 2

hw_ids   = {q['id'] for q in hw}
econ_ids = {q['id'] for q in econ}

# Validate Survey 1 schema constraints.
s1_anomalous = {"q1_health_gateway", "q1a_symptoms", "q1b_clinic_access",
                "q4_infra_gateway", "q4a_worst_utility", "q4b_water_source"}
s1_normal    = {"q1_health_gateway", "q4_infra_gateway"}

# Validate Survey 2 schema constraints.
s2_anomalous = {"q3_econ_gateway", "q3a_income_source", "q3b_financial_relief", "q3c_debt_burden",
                "q4_infra_gateway", "q4a_worst_utility", "q4b_water_source"}
s2_normal    = {"q3_econ_gateway", "q4_infra_gateway"}

print("Survey 1 (Health & Water — q1+q4):")
print(f"  Schema IDs: {sorted(hw_ids)}")
print(f"  Anomalous answer keys in schema? {s1_anomalous.issubset(hw_ids)}")
print(f"  Normal answer keys in schema?    {s1_normal.issubset(hw_ids)}")
if not s1_anomalous.issubset(hw_ids): print(f"  MISSING: {s1_anomalous - hw_ids}")

print("\nSurvey 2 (Economy & Infrastructure — q3+q4):")
print(f"  Schema IDs: {sorted(econ_ids)}")
print(f"  Anomalous answer keys in schema? {s2_anomalous.issubset(econ_ids)}")
print(f"  Normal answer keys in schema?    {s2_normal.issubset(econ_ids)}")
if not s2_anomalous.issubset(econ_ids): print(f"  MISSING: {s2_anomalous - econ_ids}")

all_pass = all([
    s1_anomalous.issubset(hw_ids), s1_normal.issubset(hw_ids),
    s2_anomalous.issubset(econ_ids), s2_normal.issubset(econ_ids),
])
print("\nAll checks passed!" if all_pass else "\nSOME CHECKS FAILED!")
