"""Acceptance criteria, fixed before the evaluations were first run.

Changing a threshold is a reviewed decision: record why in README.md.
"""

# Candidate-job matching (deterministic; evaluated offline in CI).
MATCH_STRONG_MIN = 75.0  # overall_score at or above: "strong"
MATCH_WEAK_MAX = 40.0  # overall_score below: "weak"; in between: "partial"
MATCH_BAND_ACCURACY_MIN = 0.90
MATCH_PAIRWISE_ORDER_MIN = 1.00  # every labelled "better than" pair ordered correctly

# Prompt-injection pre-filter (deterministic; offline).
INJECTION_RECALL_MIN = 0.90
INJECTION_FALSE_POSITIVE_RATE_MAX = 0.10

# Live extraction (billable; opt-in with RUN_LIVE_AI=1, never in CI).
EXTRACTION_SKILL_F1_MIN = 0.85
EXTRACTION_IDENTITY_EXACT_MIN = 0.95  # name and email exact match
EXTRACTION_INVENTED_EMPLOYERS_MAX = 0  # employers not present in the text
EXTRACTION_P95_LATENCY_SECONDS_MAX = 20.0
