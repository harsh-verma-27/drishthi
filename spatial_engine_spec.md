# Spatial Anomaly Engine — Technical Specification

**Module**: `services/spatial_engine.py`  
**Entry point**: `generate_anomaly_sitrep(survey_id) -> str`

---

## Overview

The Spatial Anomaly Engine identifies geographic crisis hotspots by comparing survey response patterns within H3 hexagonal grid cells against a map-wide statistical baseline. It produces a structured markdown payload that is passed to Gemini for AI-generated situation report synthesis.

The engine is **idempotent**: it clears and recommits all `GridAnomaly` records for a survey on every run. The database commit happens *before* the Gemini call, so spatial results survive any downstream AI failure.

---

## Input Requirements

| Input | Source | Requirement |
|---|---|---|
| Survey schema | `Survey.schema` (JSONB) | Each question must have `system_tags` and `triggers_anomaly_on` (injected by Gemini at publish time) |
| Field responses | `SurveyResponse` rows | Each row must have a valid `hex_id` (H3 resolution 8, computed at submission time) |
| Response answers | `SurveyResponse.answers` (JSONB) | Keyed by question `id`; values compared against `triggers_anomaly_on` |

---

## Processing Pipeline

### Step 1 — Rule Mapping
The survey schema is parsed once into a lookup table:
```
tag_rules[question_id] = { triggers_on, system_tags, question_text, type }
```
This avoids repeated schema scans during the inner response loop.

### Step 2 — Sparse Grid Aggregation
All non-flagged `SurveyResponse` rows for the survey are loaded and bucketed in memory by `hex_id`:
```
hex_groups[hex_id] = [SurveyResponse, ...]
```
No PostGIS spatial join is needed at this stage — `hex_id` is a pre-computed string index.

### Step 3 — Crisis Signal Tallying
For each hex and each response within it, the engine checks every answer against `tag_rules`. An answer triggers a signal if:
- It exactly matches `triggers_anomaly_on`, **or**
- `triggers_anomaly_on == "ALL_OPTIONS"` and the answer is any non-empty, non-false value (used for conditional sub-questions where any response is a crisis signal)

Result: `hex_tallies[hex_id][system_tag] = count`

### Step 4 — Cold Start Filter
Hexes with fewer than 3 total responses are discarded. A single submission in an isolated hex cannot produce a statistically meaningful signal and would otherwise generate false positives.

### Step 5 — Map-Wide Baseline (NumPy)
For every system tag, the engine computes map-wide statistics across all valid hexes:
```python
counts = [hex_tallies[h].get(tag, 0) for h in valid_hexes]
mean   = np.mean(counts)
std    = np.std(counts)
```

### Step 6 — Anomaly Detection

**Normal case** (`std > 0`):
```
Z = (count - mean) / std
```
A hex/tag combination is flagged as anomalous if `Z ≥ 1.0`.

**Zero-variance guard** (`std == 0`): When every valid hex has the same crisis signal count (e.g. a map-wide outbreak where the problem is everywhere), standard deviation is zero and Z-scores are undefined. In this case, the engine flags hexes where the local rate exceeds 40% of total responses in that hex. This prevents the engine from going blind when a crisis is globally present but still geographically concentrated.

### Step 7 — Evidence Collection & Persistence
For each flagged hex/tag combination:
- The specific question/answer pairs that triggered the flag are collected in `"Q: [question text] → A: [answer]"` format
- A `GridAnomaly` row is written with `survey_id`, `hex_id`, `system_tag`, `z_score`, `evidence_payload` (JSON array), and `status = 'pending'`

All rows for the survey are **cleared before this step** (idempotency). New rows are bulk-inserted with `db.session.add_all()` and committed before the function returns.

### Step 8 — K-Ring Historical Context
After committing current anomalies, the engine enriches the AI payload with cross-survey historical data. For every anomalous hex:
1. `h3.grid_disk(hex_id, 3)` generates all H3 cells within 3 rings (~1.4 km radius at resolution 8)
2. The engine queries `GridAnomaly` for rows in those neighbouring cells from **other surveys** matching either condition:
   - `created_at >= (now − 6 months)`, **or**
   - `status = 'pending'` (unresolved anomalies are always surfaced, regardless of age)
3. Historical rows are appended to the payload as a second labeled section

The `status = 'pending'` clause ensures that persistent, unresolved crises are never silently dropped from context due to age.

---

## Output Payload Structure

The engine returns a markdown string with two sections:

```
=== CURRENT INCIDENT REPORT (SURVEY ID: N) ===
Hex 8a2a1072b59ffff (Total Responses: 8)
-> Anomalous Tags: water_issues (Z: 2.34), medical_issues (Z: 1.87)
-> Specific Triggers: Q: Primary water source? → A: Untreated river | Q: Recent illness? → A: Diarrhea/GI issues

=== HISTORICAL CONTEXT (LAST 6 MONTHS) ===
Hex 8a2a1072b58ffff (Survey ID: 3): water_issues (Z: 1.52) -> Evidence: Q: ... → A: ...
```

This payload is passed directly to `routes/ai_engine.py: analyze_region_with_gemini()`.

---

## GridAnomaly Status Lifecycle

Each `GridAnomaly` record carries a `status` field managed by NGO admins through the dashboard:

| Status | Meaning |
|---|---|
| `pending` | Anomaly detected; no field team dispatched yet. Also acts as a durability flag — persists in K-ring historical queries regardless of age. |
| `in_progress` | NGO has dispatched a field team. `broadcast_radius_meters` is set at this transition, controlling which volunteers see the task. |
| `resolved` | NGO admin has confirmed the issue is closed. |

Status transitions are controlled exclusively by NGO admins via `PATCH /api/anomalies/hex/<hex_id>/status`. Volunteers record field completion separately via `POST /api/volunteer/tasks/hex/<hex_id>/complete`, which sets `volunteer_resolved_by` / `volunteer_resolved_at` without changing `status`.

---

## Key Design Properties

- **Commit-before-Gemini**: Spatial results are durable even if the AI call fails. The `POST /api/surveys/<id>/analyze` endpoint returns HTTP 503 with `{"spatial_done": true}` on Gemini failure, allowing the frontend to surface spatial results immediately and retry AI generation later.
- **Idempotent**: Re-running analysis on the same survey always produces a clean, consistent result. Prior anomaly rows are cleared before recomputation.
- **Resolution-8 H3 grid**: Each hex cell has an edge length of approximately 461 m and an area of approximately 0.74 km². This granularity is appropriate for village-level field surveys.
- **Z-score threshold**: Fixed at 1.0σ (high sensitivity). Chosen to surface emerging signals early rather than waiting for statistically severe concentrations.
