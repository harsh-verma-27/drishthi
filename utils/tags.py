"""Defines system tag terminology and localized taxonomy."""

SYSTEM_TAGS = [
    {"name": "water_issues",          "label": "Water Issues"},
    {"name": "medical_issues",        "label": "Medical Issues"},
    {"name": "infrastructure_issues", "label": "Infrastructure Issues"},
    {"name": "economic_distress",     "label": "Economic Distress"},
    {"name": "education_issues",      "label": "Education Issues"},
    {"name": "food_scarcity",         "label": "Food Scarcity"},
    {"name": "shelter_issues",        "label": "Shelter Issues"},
    {"name": "sanitation_issues",     "label": "Sanitation Issues"},
    {"name": "environment_issues",    "label": "Environment Issues"},
    {"name": "safety_issues",         "label": "Safety Issues"},
]

# Array of tag nomenclature for database queries.
SYSTEM_TAG_NAMES = [t["name"] for t in SYSTEM_TAGS]

# Set structure for optimized membership resolution.
SYSTEM_TAG_NAMES_SET = set(SYSTEM_TAG_NAMES)

# Serialized tag representation for AI prompt integration.
SYSTEM_TAGS_PROMPT_LIST = ", ".join(SYSTEM_TAG_NAMES)
