SURVEY_TEMPLATES = {
    "comprehensive_demographic": {
        "title": "Comprehensive Community Needs Assessment",
        "objective": "Identify localized friction points in healthcare, education, livelihood, and infrastructure to direct targeted government or NGO interventions.",
        "schema": [
            
            # Healthcare diagnostic parameters.
            {
                "id": "q1_health_gateway",
                "type": "boolean",
                "question": "GATEWAY: Has anyone in this household experienced severe health issues or lacked access to medical care in the last 30 days?",
                "triggers_anomaly_on": True,
                "system_tags": ["medical_issues"]
            },
            {
                "id": "q1a_symptoms",
                "type": "select",
                "question": "What was the primary health issue experienced?",
                "options": ["Vector-borne (Fever/Malaria/Dengue)", "Waterborne (Diarrhea/GI issues)", "Respiratory Illness", "Lack of Chronic Meds (Insulin, BP)"],
                "show_if": { "parent_id": "q1_health_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["medical_issues"]
            },
            {
                "id": "q1b_clinic_access",
                "type": "select",
                "question": "Why was adequate medical care not received?",
                "options": ["Clinic too far / No transport", "Clinic closed / Unstaffed", "Treatment too expensive", "Medicines out of stock"],
                "show_if": { "parent_id": "q1_health_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["medical_issues", "infrastructure_issues"]
            },
            {
                "id": "q1c_health_debt",
                "type": "boolean",
                "question": "Did the household have to take out high-interest loans or sell assets to cover these recent medical issues?",
                "show_if": { "parent_id": "q1_health_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["economic_distress", "medical_issues"]
            },

            # Education accessibility metrics.
            {
                "id": "q2_edu_gateway",
                "type": "boolean",
                "question": "GATEWAY: Are there children in this household (ages 6-16) who are currently NOT attending school regularly?",
                "triggers_anomaly_on": True,
                "system_tags": ["education_issues"]
            },
            {
                "id": "q2a_dropout_reason",
                "type": "select",
                "question": "What is the primary reason for school absence?",
                "options": ["Distance/Lack of safe transport", "Required for agricultural/household labor", "Inadequate school sanitation/toilets", "Unable to afford fees/materials"],
                "show_if": { "parent_id": "q2_edu_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["education_issues", "economic_distress"]
            },
            {
                "id": "q2b_demographic_absent",
                "type": "select",
                "question": "Which demographic in the household is primarily missing school?",
                "options": ["Mostly Female Children", "Mostly Male Children", "Both Equally"],
                "show_if": { "parent_id": "q2_edu_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["education_issues"]
            },
            {
                "id": "q2c_meal_scheme",
                "type": "boolean",
                "question": "Are the children who are missing school also missing out on their primary daily nutrition (e.g., Mid-Day Meal scheme) as a result?",
                "show_if": { "parent_id": "q2_edu_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["food_scarcity", "education_issues"]
            },

            # Economic distress and livelihood indicators.
            {
                "id": "q3_econ_gateway",
                "type": "boolean",
                "question": "GATEWAY: Has this household experienced a severe loss of primary income or agricultural yield in the current season?",
                "triggers_anomaly_on": True,
                "system_tags": ["economic_distress"]
            },
            {
                "id": "q3a_income_source",
                "type": "select",
                "question": "What is the primary source of income that was affected?",
                "options": ["Agriculture/Farming Yield", "Daily Wage / Manual Labor", "Small Retail / Handicrafts", "Livestock / Dairy"],
                "show_if": { "parent_id": "q3_econ_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["economic_distress"]
            },
            {
                "id": "q3b_financial_relief",
                "type": "select",
                "question": "Is the household successfully receiving applicable government financial relief or pensions (e.g., PM-KISAN, widow pension)?",
                "options": ["Yes, receiving fully", "Receiving partially / Delayed", "Eligible but unable to access/process", "Not eligible"],
                "show_if": { "parent_id": "q3_econ_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["economic_distress"]
            },
            {
                "id": "q3c_debt_burden",
                "type": "boolean",
                "question": "Has the household taken on informal loans (e.g., local moneylenders) in the past 3 months to cope with this loss of income?",
                "show_if": { "parent_id": "q3_econ_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["economic_distress"]
            },

            # Infrastructure and public utility metrics.
            {
                "id": "q4_infra_gateway",
                "type": "boolean",
                "question": "GATEWAY: Is this household currently facing chronic, daily failures in basic utilities (water, power, transit)?",
                "triggers_anomaly_on": True,
                "system_tags": ["infrastructure_issues"]
            },
            {
                "id": "q4a_worst_utility",
                "type": "select",
                "question": "Which infrastructure failure is causing the most severe daily disruption?",
                "options": ["Contaminated / No Drinking Water", "Grid Electricity (< 10 hours/day)", "Impassable / Flooded Local Roads", "No Public Transit Access"],
                "show_if": { "parent_id": "q4_infra_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["infrastructure_issues"]
            },
            {
                "id": "q4b_water_source",
                "type": "select",
                "question": "If water is an issue, what is the current backup source?",
                "options": ["Purchasing private water", "Untreated natural source (river/pond)", "Shared community handpump", "No backup available"],
                "show_if": { "parent_id": "q4_infra_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["water_issues", "infrastructure_issues"]
            },
            {
                "id": "q4c_power_impact",
                "type": "select",
                "question": "If electricity is a major failure, what is the most severe impact on the household?",
                "options": ["Unable to pump water", "Children cannot study at night", "Loss of livelihood/business", "Not applicable"],
                "show_if": { "parent_id": "q4_infra_gateway", "value": True },
                "triggers_anomaly_on": "ALL_OPTIONS",
                "system_tags": ["infrastructure_issues"]
            }
        ]
    }
}