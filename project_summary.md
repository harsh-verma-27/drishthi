# Drishthi — AI-Driven Geospatial Field Command Center

Drishthi (Sanskrit/Hindi: "vision" or "sight") is a platform built for NGOs operating in the field. It turns scattered GPS-tagged survey responses into statistically detected crisis hotspots, AI-generated situation reports, and actionable dispatch tasks — all on a live map.

---

## The Problem It Solves

NGOs conducting field operations know something is wrong in a region before they can prove it. Their data is scattered across paper forms, spreadsheets, and anecdotal reports from volunteers. There is no way to see the pattern until all the data is in one place, on a map, with the noise removed.

Drishthi closes that gap: field volunteers submit structured surveys with GPS coordinates, a spatial anomaly engine detects which hexagonal grid cells are statistically anomalous, and Gemini AI writes a situation report with per-location triage instructions. NGO admins dispatch tasks to nearby volunteers with matching skills. The right person, in the right place, gets the right task.

---

## Core Features

### 1. AI-Validated Survey Builder
- NGO admins build surveys in a visual form builder — boolean and select questions, with gateway + sub-question support
- A 2-phase sub-question workflow guides question creation: clicking `+` below a boolean/select question prompts "Sub-question or New Question?", then asks which answer value triggers the sub-question's appearance
- On publish, Gemini validates the schema for coherence and rejects gibberish surveys with reasoning
- Valid surveys are auto-enriched: Gemini injects `system_tags` (which crisis category each question measures) and `triggers_anomaly_on` (the exact answer value that signals a crisis) into every question
- A live Google Maps picker lets the admin set the survey's geofenced collection zone (target lat/lng + radius)

### 2. Three-Stage Survey Lifecycle
```
pending → active → finished
```
- `pending`: Survey created and enriched by Gemini, not yet deployed to volunteers
- `active`: Deployed — volunteers can see and submit responses; geofence enforced on every submission
- `finished`: Locked — no more submissions; spatial analysis and AI report available

Finishing a survey is instant (no AI call). Analysis is a separate, independently retryable operation.

### 3. Spatial Anomaly Engine
- Every field submission is indexed to an H3 hexagonal grid cell at resolution 8 (~460 m edge length)
- On analysis, responses are grouped by hex cell; each cell's crisis signal counts are tallied per system tag
- **Z-score detection**: NumPy computes map-wide mean and standard deviation per tag. Cells with Z ≥ 1.0 are flagged as anomalous
- **Zero-variance guard**: If all cells have the same count (std = 0), cells where the local rate exceeds 40% of submissions are still flagged
- **Cold start filter**: Cells with fewer than 3 responses are excluded to prevent spurious single-submission anomalies
- **K-Ring historical context**: For each anomalous hex, the engine looks up GridAnomaly records from neighbouring cells (H3 k=3 ring, ~1.4 km) from other surveys in the last 6 months, appending them to the Gemini payload for cross-survey pattern detection

### 4. Retryable AI Situation Report
- The spatial engine commits `GridAnomaly` rows to the database **before** calling Gemini — so spatial data survives a Gemini 503
- On Gemini failure, the API returns HTTP 503 with `{"spatial_done": true}` and the frontend offers an immediate retry — no data is lost
- On success, the full situation report is cached in `Survey.last_analysis_text`; subsequent loads are served from cache without re-running the AI
- Gemini's response must include a `### Urgent Triage Needs` section with per-hex action bullet blocks — `parse_hex_sitreps()` parses this section and backfills `hex_sitrep` on each `GridAnomaly` row, surfacing location-specific triage briefs in the dashboard

### 5. NGO Command Center Dashboard
- **3-column locked viewport**: survey list + analysis panel (left), Google Maps always visible (centre), urgent needs task inbox (right)
- Survey panel adapts to lifecycle stage: `pending` shows schema preview + Deploy; `active` shows Finish Survey; `finished` shows Analyze + cached SitRep + heatmap
- **Urgent Needs panel**: anomalies grouped by hex location, filterable by tag or hex ID, sortable. Each hex group shows worst-case status (pending > in_progress > resolved)
- **Dispatch modal**: clicking "Dispatch Team" opens a radius slider (100 m–5 km, default 1 km) and an optional instruction field. Per-issue tag toggles let the admin dispatch only specific crisis types within a hex
- NGO admins can mark dispatched hexes resolved from the same panel; volunteer field completion reports are shown inline

### 6. Volunteer Field App
- **Task inbox**: cross-NGO `in_progress` anomalies, filtered server-side by (a) volunteer's registered location within the dispatch `broadcast_radius_meters` and (b) anomaly `system_tag` in volunteer's skill set — sorted by Z-score descending, with skill-matched tasks boosted to the top
- **Skill profile**: volunteers set crisis specialisations (water, medical, infrastructure, economic, food, shelter, sanitation, environment, safety) via an avatar panel; task list reorders immediately on save
- **Survey submission**: GPS-tagged form with offline queuing — failed submissions save to `localStorage` and sync when connectivity is restored; GPS accuracy captured alongside coordinates
- **Dual-resolution model**: volunteers mark field tasks done via `POST /api/volunteer/tasks/hex/<hex_id>/complete` (sets `volunteer_resolved_by/at`); `GridAnomaly.status` can only be moved to `resolved` by an NGO admin

### 7. Security & Infrastructure
- **CSRF protection**: Flask-WTF `CSRFProtect` on all HTML form routes; JSON API blueprints exempted (they use `fetch()` with JSON bodies)
- **Rate limiting**: `POST /api/surveys/publish` limited to 1 request/minute per IP — guards the Gemini AI call. Backed by Upstash Redis for persistence across restarts
- **Session-enforced submissions**: `volunteer_id` is read from `session.get('user_id')` server-side — client-provided IDs are never trusted
- **Geofence enforcement**: Haversine distance check on every survey submission against `target_lat/lng + allowed_radius_meters`; submissions outside the zone are rejected with a 403
- **SECRET_KEY guard**: `create_app()` raises `RuntimeError` on startup if `SECRET_KEY` is absent
- **CORS restriction**: origins restricted to `CORS_ORIGINS` env var (defaults to `http://localhost:5000`)
- **Gemini resilience**: 60 s timeout; 2× retry on 503/UNAVAILABLE with 3 s delay; active model `gemini-2.5-flash-lite`

### 8. System Tag Taxonomy
Ten standardised crisis categories form the backbone of anomaly detection, skill matching, and AI enrichment:

`water_issues` · `medical_issues` · `infrastructure_issues` · `economic_distress` · `education_issues` · `food_scarcity` · `shelter_issues` · `sanitation_issues` · `environment_issues` · `safety_issues`

Tag names are defined once in `utils/tags.py` (Python) and `static/js/tags.js` (frontend). All validation, Gemini prompts, skill matching, and UI rendering derive from these two files — no tag names are hardcoded elsewhere.

---

## Technology Stack

| Layer | Technology |
|---|---|
| Backend | Flask (Python), SQLAlchemy, Gunicorn |
| Database | PostgreSQL + PostGIS (geography columns, spatial types) |
| Spatial | H3-py v4.4.2 (hex indexing), GeoAlchemy2, Shapely, NumPy |
| AI | Google Gemini API (`gemini-2.5-flash-lite`) |
| Frontend | Alpine.js, Tailwind CSS (CDN), Marked.js, Google Maps JS API |
| Auth | Flask sessions, Werkzeug PBKDF2 password hashing, Flask-WTF CSRF |
| Rate Limiting | Flask-Limiter + Upstash Redis |
| Hosting | Render (web service), Supabase (PostgreSQL), Upstash (Redis) |

---

## Roadmap

- In-app real-time notifications (task dispatched, survey published)
- Task claiming / locking to prevent two volunteers working the same hex simultaneously
- Volunteer self-registration via NGO invite code
- Form builder template picker and drag-to-reorder questions
- GPS accuracy-based response weighting in the anomaly engine
