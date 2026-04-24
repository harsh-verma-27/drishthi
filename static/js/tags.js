/**
 * Frontend tag styling configuration.
 * Defines badge classes and fallback system tags.
 */

window.TAG_COLORS = {
    water_issues:          'bg-blue-500/20 text-blue-400',
    medical_issues:        'bg-rose-500/20 text-rose-400',
    infrastructure_issues: 'bg-orange-500/20 text-orange-400',
    economic_distress:     'bg-yellow-500/20 text-yellow-400',
    education_issues:      'bg-purple-500/20 text-purple-400',
    food_scarcity:         'bg-green-500/20 text-green-400',
    shelter_issues:        'bg-indigo-500/20 text-indigo-400',
    sanitation_issues:     'bg-teal-500/20 text-teal-400',
    environment_issues:    'bg-lime-500/20 text-lime-400',
    safety_issues:         'bg-red-500/20 text-red-400',
};

// Fallback taxonomy prior to runtime initialization.
window.SYSTEM_TAGS_FALLBACK = [
    'water_issues',
    'medical_issues',
    'infrastructure_issues',
    'economic_distress',
    'education_issues',
    'food_scarcity',
    'shelter_issues',
    'sanitation_issues',
    'environment_issues',
    'safety_issues',
];
