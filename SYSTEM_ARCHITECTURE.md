# Drishthi — System Architecture

## AI-Driven Geospatial Command Center for NGO Field Data Collection

---

## 1. High-Level System Overview

Drishthi solves a specific coordination problem: NGOs know something is wrong in a region, but their field data is scattered across paper forms, disconnected spreadsheets, and anecdotal reports. You can't see the pattern until you see all the data at once, on a map.

The system does three things in sequence:

1. **Collect** — Field volunteers use a mobile-friendly web form to answer structured surveys and attach their live GPS coordinates to every answer. The form works offline and queues submissions in `localStorage` until connectivity is restored.

2. **Detect** — When an NGO admin triggers analysis, the spatial engine groups all responses into H3 hexagonal grid cells, runs Z-score statistics across the map to find which cells are statistically anomalous, and writes those anomalies to the database as actionable `GridAnomaly` records.

3. **Dispatch** — The NGO dashboard displays the AI-generated situation report alongside an interactive map. Volunteers see only the tasks that belong to their NGO, sorted by urgency and personal skill match. They claim tasks, navigate to the hex cell, and mark them resolved.

```
[Volunteer Field App]  →  GPS + Answers  →  [Flask API]
                                                  ↓
                                      [H3 Hex Aggregation + Z-Score]
                                                  ↓
                                         [GridAnomaly Table]
                                                  ↓
                                      [Gemini SitRep Generation]
                                                  ↓
                                       [NGO Dashboard + Task Dispatch]
```

**Primary data flow**: Raw GPS-tagged survey responses → statistical anomaly detection → AI narrative synthesis → task dispatch to volunteers.

---

## 2. The Data Models & State

### Entity Relationship

```
User (ngo_admin)
  │ ngo_id ──────────────────────────────────────┐
  │                                               │
  ▼                                               │
Survey (ngo_id FK)  ◄──────────── SurveyResponse (survey_id FK)
  │ id                               volunteer_id FK → User (volunteer)
  │                                  hex_id  (H3 cell string)
  │                                  answers (JSONB)
  │                                  location (PostGIS Geography)
  │
  └──► GridAnomaly (survey_id FK)
         hex_id
         system_tag
         z_score
         evidence_payload (JSONB)
         status: pending → in_progress → resolved
         hex_sitrep (AI-written triage notes per hex)
```

### Model-by-Model Explanation

**User**
The system has two user roles: `ngo_admin` and `volunteer`. Both live in the same `users` table, differentiated by `role`. Critically, `ngo_id` is the tenant scoping key — an NGO admin's user ID *is* their `ngo_id` (e.g., `NGO-A1B2C3D4`). Every volunteer stores the same `ngo_id` string, which creates the chain that scopes all data. The `skills` column (JSONB array) stores which crisis categories (`water_issues`, `medical_issues`, etc.) the volunteer specialises in — this is used to re-order their task list.

**Survey**
A survey is a form template owned by an NGO. Its core is the `schema` column — a JSONB array of question objects. Each question, after AI enrichment, carries `system_tags` (which crisis category it measures) and `triggers_anomaly_on` (the exact answer value that signals a crisis). The `status` field tracks a three-stage lifecycle: `pending` (created, not yet deployed) → `active` (live, accepting field responses) → `finished` (locked; no more submissions; analysis available). `target_lat/lng + allowed_radius_meters` defines the geofenced collection zone.

**SurveyResponse**
Each field submission. Stores the volunteer's GPS point as a PostGIS `Geography` type (for accurate distance calculations), the H3 hex cell ID computed at submission time (resolution 8, ~460m edge length), and the raw `answers` JSONB. The `is_flagged` boolean lets admins suppress spam rows from analysis without deleting them. `accuracy_meters` tracks GPS quality.

**GridAnomaly**
The output of spatial analysis. One row is created per *tag* per *hex cell* when that combination is statistically anomalous. This is important: a single hex might produce 3 `GridAnomaly` rows if it has elevated `water_issues`, `medical_issues`, and `food_scarcity` simultaneously. The `evidence_payload` stores the specific question/answer pairs that triggered the anomaly (as a JSON array of strings). After AI analysis, `hex_sitrep` is backfilled with the per-hex triage bullet points parsed from the Gemini response. `status` is the NGO-controlled dispatch lifecycle column. `broadcast_radius_meters` is set by the NGO admin at dispatch time and controls which volunteers can see the task. `volunteer_resolved_by` (FK to `users.id`) and `volunteer_resolved_at` (UTC timestamp) record the volunteer who reported field action complete — these fields are set independently of `status` so the NGO retains sole resolution authority.

### State Machine

Every `GridAnomaly` moves through a strict state machine:

```
pending → in_progress → resolved
```

- `pending`: Anomaly detected, no one has claimed it
- `in_progress`: Dispatched by NGO; volunteers can see and respond
- `resolved`: NGO admin has confirmed field action complete

The NGO dashboard updates `status` globally per hex (all tags in a hex move together). **Only `ngo_admin` role may change `status`** on any endpoint. The `pending → in_progress` transition additionally requires `broadcast_radius_meters` (100–5000 m) and is initiated via a radius slider modal.

Separate from `status`, volunteers track their own field completion via `volunteer_resolved_by` / `volunteer_resolved_at`. These are set by `POST /api/volunteer/tasks/hex/<hex_id>/complete` and never change `status`. The NGO reviews the volunteer log before deciding to move `status → resolved`.

---

## 3. The Core Workflows (Step-by-Step)

### 3A. The Volunteer Flow: From Field to Database

**Step 1 — Load the form**
The volunteer navigates to `/volunteer-form/<survey_id>`. The `surveyRunner` Alpine component (`volunteer_form.js`) fetches the survey schema from `GET /api/surveys/<id>`. The questions render dynamically, with conditional sub-questions hidden by `show_if` logic evaluated client-side.

**Step 2 — Answer and submit**
When the volunteer hits submit, the form calls `navigator.geolocation.getCurrentPosition()`. GPS acquisition happens with `enableHighAccuracy: true`. Only after a GPS fix is obtained does the form package `{answers, lat, lng, accuracy_meters}` and POST it to `/api/surveys/<id>/submit`.

**Step 3 — Offline handling**
If the network request throws a `TypeError: Failed to fetch`, the payload is saved to `localStorage` under the key `offlineSurveyQueue` as a JSON array. The form shows a "Saved locally" message. When the volunteer returns online, `syncOffline()` iterates the queue in reverse, replays each submission, and removes successful entries from the queue.

**Step 4 — Server-side processing**
The backend (`routes/surveys.py: submit_response`) does three things:
1. **Geofence check**: If the survey has `target_lat/lng + allowed_radius_meters`, the Haversine formula checks whether the volunteer's GPS coordinates fall within the permitted zone. Submissions outside the zone are rejected with a 403.
2. **H3 indexing**: `h3.latlng_to_cell(lat, lng, 8)` converts coordinates to a 15-character hex cell ID at resolution 8.
3. **Persist**: A `SurveyResponse` row is written with the PostGIS `POINT` geometry, the H3 hex ID, and the answers JSONB.

---

### 3B. The Data Engine Flow: Inside `spatial_engine.py`

This is the core intelligence of the system. It runs when the NGO admin triggers `POST /api/surveys/<id>/analyze`.

**Step 1 — Load and filter**
All non-flagged `SurveyResponse` rows for the survey are fetched. All previous `GridAnomaly` records for this survey are deleted (the operation is idempotent — re-running analysis replaces prior results). The survey's `schema` is parsed to extract `tag_rules`: a mapping of `question_id → {triggers_on, tags, question_text}`.

**Step 2 — H3 grouping (Sparse Grid)**
Responses are bucketed into a Python dictionary keyed by `hex_id`. Each bucket is a list of `SurveyResponse` objects. This is purely in-memory — no PostGIS spatial join needed at this stage.

**Step 3 — Tally crisis signals per hex**
For each hex bucket, the engine iterates every response's answers against the `tag_rules`. If an answer matches `triggers_anomaly_on` (either an exact value, or "any non-empty" for `ALL_OPTIONS` sub-questions), the associated `system_tags` are incremented. The result is `hex_tallies`: `{hex_id → {tag → count}}`.

**Step 4 — Cold start filter**
Hexes with fewer than 3 responses are discarded. This prevents single-submission hexes from generating statistically meaningless anomalies.

**Step 5 — Map-wide Z-score statistics**
For every tag across all valid hexes, the engine computes the map-wide mean and standard deviation using NumPy:
```
counts = [hex_tallies[hex].get(tag, 0) for hex in valid_hexes]
mean = np.mean(counts)
std  = np.std(counts)
```

**Step 6 — Flag anomalous hex/tag combinations**
For each hex and each tag:
- If `std > 0`: compute `z_score = (count - mean) / std`. Flag if `z_score ≥ 1.0`.
- If `std == 0` (zero-variance guard — all hexes have the same count): flag if the local rate exceeds 40% of submissions. This handles maps where a problem is globally present but you still want to surface high-concentration cells.

**Step 7 — Build evidence payload and persist**
For each flagged hex/tag combination:
- Specific question/answer pairs that triggered the anomaly are collected into `tag_evidence`.
- A `GridAnomaly` row is created with `survey_id`, `hex_id`, `system_tag`, `z_score`, and `evidence_payload` (JSON array of "Q: ... → A: ..." strings).
- All rows are bulk-inserted with `db.session.add_all()`.

**Step 8 — K-Ring historical context**
For every anomalous hex, `h3.grid_disk(hex_id, 3)` generates all H3 cells within 3 rings (approximately a 1.4 km radius at resolution 8). The engine queries `GridAnomaly` for rows in those neighboring cells from *other* surveys within the last 6 months, OR rows still in `pending` status (unresolved regardless of age). This historical section is appended to the payload sent to Gemini, giving the AI temporal context.

---

### 3C. The Survey Finish & Retryable Analysis Flow

Survey closure and analysis are two distinct, independently retryable operations.

**Finish (`PATCH /api/surveys/<id>/finish`)**
The NGO admin clicks "Finish Survey" when field collection is complete. This endpoint does exactly one thing: sets `survey.status = 'finished'` and commits. No spatial engine, no Gemini call. The survey is immediately locked — volunteers can no longer submit responses — and the response returns a "Click Analyze to generate the situation report" message. The frontend transitions the UI to the Finished panel, which shows an "Analyze" button.

**Analyze (`POST /api/surveys/<id>/analyze`)**
The NGO admin triggers analysis at any point after a survey is `finished`. The endpoint:
1. Runs `generate_anomaly_sitrep()` (spatial engine) — this **commits** `GridAnomaly` rows to the database before returning the payload string.
2. Passes the payload to Gemini (`analyze_region_with_gemini()`).
3. If Gemini returns `None` (e.g., 503 UNAVAILABLE): the endpoint returns HTTP 503 with `{"spatial_done": true, "error": "Gemini unavailable — spatial analysis saved. Click Analyze to retry."}`. The `GridAnomaly` rows are already committed and safe. The frontend shows "Gemini Unavailable — Click Analyze to retry" and immediately fetches the anomaly panel to show the spatial results.
4. If Gemini succeeds: caches `last_analysis_text` + `last_analyzed_at` on the survey, backfills `hex_sitrep` on each `GridAnomaly`, and returns the full SitRep.

**Why this matters**: Before this split, `finish_survey()` called Gemini directly. A 503 left the survey permanently stuck in `finished` with no data and no retry path. The decoupled design means Finish is instant and Analyze is always retryable regardless of Gemini availability.

**`get_last_gemini_error()` helper** (`routes/ai_engine.py`): A module-level `_last_error` list stores the last exception string from `analyze_region_with_gemini()`. `get_last_gemini_error()` exposes it so `analyze_survey()` can include the raw Gemini error message in the 503 response body for debugging.

---

### 3D. The AI Synthesis Flow

After the spatial engine returns its dense markdown payload, `routes/surveys.py: analyze_survey` handles the Gemini interaction.

**The prompt structure**
The payload sent to Gemini has two sections:
```
=== CURRENT INCIDENT REPORT (SURVEY ID: X) ===
Hex <id> (Total Surveys: N)
-> Anomalous Tags: water_issues (Z: 2.3), medical_issues (Z: 1.8)
-> Specific Triggers Extracted: Q: ... -> A: ... | Q: ... -> A: ...

=== HISTORICAL CONTEXT (LAST 6 MONTHS) ===
Hex <id> (Survey ID: Y): water_issues (Z: 1.5) -> Evidence: ...
```

Gemini is then instructed to:
1. Identify the primary root cause across clustered anomalous hexes
2. Explain the socio-economic domino effect
3. Cross-reference current vs. historical data for patterns
4. Produce a mandatory `### Urgent Triage Needs` section with per-hex action item blocks

**The rigid output contract**
The prompt enforces a precise format for the triage section:
```
### Urgent Triage Needs
Hex <hex_id>:
- <action item>
- <action item>

Hex <hex_id>:
- <action item>
```
This rigid format exists for one reason: it is machine-parseable.

**The `parse_hex_sitreps()` parser**
After receiving Gemini's response, a regex parser extracts the triage section and maps each hex ID to its bullet points. This is then used to backfill `hex_sitrep` on every matching `GridAnomaly` row. The complete SitRep text is cached in `Survey.last_analysis_text`.

**Cache check**
On subsequent calls to `analyze_survey`, the system compares `Survey.last_analyzed_at` against the `created_at` timestamp of the most recent response. If the analysis is newer than the newest response, the cached result is returned immediately (no Gemini call, no re-computation).

---

### 3E. The NGO Dashboard Flow

The NGO dashboard (`ngo_dashboard.html` + `ngo_dashboard.js`) is a single-page Alpine.js application split into tabs.

**View Tab — Survey + Map Command Center**
1. On load, `fetchSurveys()` calls `GET /api/surveys` (NGO-scoped via session), `fetchAnomalies()` calls `GET /api/anomalies`, and `fetchProfile()` calls `GET /api/me`. The NGO's name (from the profile) is displayed in the top-right corner of the navbar.
2. Clicking a survey calls `selectSurvey(s)`, which drives the centre panel based on survey status:
   - **`pending`**: Displays the question schema preview with a Deploy button.
   - **`active`**: Shows data-collection controls — a Finish Survey button to lock the survey when collection is complete.
   - **`finished`**: Shows an Analyze button. If `last_analysis_text` is present, the cached SitRep renders immediately via Marked.js and the response heatmap is loaded. If not, the panel prompts the admin to run analysis.
3. Clicking "Analyze" calls `POST /api/surveys/<id>/analyze`. On success, the SitRep is rendered via `marked.parse()`. On 503, a "Gemini Unavailable — Click Analyze to retry" message appears while the anomaly panel refreshes to show already-committed spatial results.
4. **Heatmap lifecycle**: The heatmap loads only for `finished` surveys that have `last_analysis_text`. Active surveys show collection controls only — the heatmap is suppressed during active data collection to avoid premature pattern inference.

**Toast Notification System**
A fixed-position bottom-right toast overlay is wired to Alpine state (`toast: {show, message, type}`). `showToast(message, type, duration)` sets the state and auto-dismisses after the configured timeout. Entry/leave CSS transitions are defined inline.

**Urgent Needs Panel**
The `allAnomalies` array is grouped by hex ID client-side in `getAnomaliesByHex()`. Each hex group shows its worst status (pending > in_progress > resolved). The NGO admin can:
- Filter by hex ID substring or system tag
- Toggle resolved anomalies on/off
- Click a hex to pan the Google Maps instance to the hex centre and draw a circle overlay
- **Dispatch** a pending hex: "Dispatch Team" opens a modal with a 100 m–5 km radius slider (default 1 km) and an optional instruction message. Per-issue tag toggles let the admin dispatch only specific crisis types within a hex. Confirming sends `PATCH /api/anomalies/hex/<hex_id>/status` with `{status: 'in_progress', broadcast_radius_meters: N}`. The radius is stored on all `GridAnomaly` rows for that hex and controls which volunteers receive the task.
- Mark a dispatched hex resolved via the same panel

**Create Tab — Survey Builder**
The builder provides a visual question editor. The NGO admin builds a question list, each with type (`boolean` or `select`), optional conditions (`show_if`), and free-text question text. A separate Google Maps instance lets the admin click a location to set `target_lat/lng` and drag a radius circle to define the geofenced collection zone. On publish, the schema is sent to `POST /api/surveys/publish` where Gemini validates it for coherence and auto-enriches every question with `system_tags` and `triggers_anomaly_on`. The survey is stored with `status='pending'`. The admin then deploys it via `PATCH /api/surveys/<id>/deploy`, transitioning it to `status='active'` and making it visible to volunteers in that NGO.

**Alpine + Google Maps isolation**
Maps SDK objects (`map`, `Marker`, `Circle`, `HeatmapLayer`) are stored in a module-level plain object `_maps` (or `_vmaps` in the volunteer app) that lives *outside* Alpine's reactive proxy. If you store a Maps object as `this.map = new google.maps.Map(...)`, Alpine wraps it in a `Proxy`, which intercepts method calls like `.setMap()` and breaks them silently. The fix is to never let Alpine touch Maps objects directly — only store primitive flags (`heatmapActive: bool`, `selectedHex: string`) in Alpine state.

---

### 3F. The Dispatch & Volunteer Matching Flow

This flow explains how a detected anomaly becomes a task visible to the right volunteer.

**Step 1 — NGO admin reviews the Urgent Needs panel**
After analysis, anomalies appear as `pending` in the panel. The NGO admin clicks "Dispatch Team" on a hex group.

**Step 2 — Radius selection modal**
A modal appears with a slider (100 m–5 km, default 1 km) and an optional instruction field. The radius encodes how wide a net to cast for volunteer recruitment. A narrow radius targets hyper-local responders; a wider radius is used for specialist-scarce areas.

**Step 3 — Dispatch PATCH**
On confirm, `PATCH /api/anomalies/hex/<hex_id>/status` fires with `{status: 'in_progress', broadcast_radius_meters: N}`. The server:
- Validates caller is `ngo_admin`
- Validates radius is between 100–5000 m
- Bulk-updates all `GridAnomaly` rows for that hex: sets `status = 'in_progress'` and `broadcast_radius_meters = N`

**Step 4 — Volunteer task fetch**
When `GET /api/volunteer/tasks` is called, the server:
1. Resolves the volunteer's registered GPS point from PostGIS (Shapely `wkb.loads`)
2. Queries all `in_progress` anomalies where `broadcast_radius_meters IS NOT NULL` and `system_tag IN volunteer.skills`
3. For each candidate anomaly, computes `h3.cell_to_latlng(hex_id)` to get the hex centre, then runs a Haversine distance check against the volunteer's location
4. Keeps only anomalies where `distance ≤ broadcast_radius_meters`
5. Injects `hex_center`, `survey_title`, and `volunteer_resolved_name` (batch-fetched from `users` table) into each row
6. Returns the filtered list sorted by `z_score DESC`

The volunteer dashboard then groups the flat row list by `hex_id` client-side, producing one card per physical location. Each card shows only the anomaly tags that match the volunteer's skills (already filtered by step 2). A volunteer with water and medical skills visiting a hex with three anomalous tags sees a single card with two tag badges.

The result: without any manual assignment, each volunteer's inbox shows exactly the dispatched crises they are geographically close to and specifically trained for, deduplicated by location.

### 3G. The Auth & Landing Flow

**Landing Page (`/`)**
Public-facing entry point. Details the platform's three-stage mission (Collect → Detect → Dispatch) in a dark-mode interface with a continuous spatial grid background. "Get Started" buttons adapt based on whether a session exists — authenticated users are directed straight to their dashboard.

**Unified Auth Portal (`register.html`)**
Both `/login` and `/register` routes render the same template (`register.html`) with different `active_tab` arguments. A single page handles three tabs: Sign In, Volunteer Registration, and NGO Registration. `window.history.replaceState` updates the URL cleanly between tabs without a page reload. All form submissions are protected by Flask-WTF CSRF tokens and POST to separate backend routes (`/login`, `/register/volunteer`, `/register/ngo`).

---

## 4. API Endpoint Reference

| Method | Endpoint | Who calls it | What it does |
|--------|----------|-------------|--------------|
| `GET` | `/api/surveys` | NGO dashboard, Volunteer app | Lists surveys scoped to caller's `ngo_id` |
| `GET` | `/api/surveys/<id>` | Volunteer form | Returns full survey schema |
| `POST` | `/api/surveys/publish` | NGO dashboard | Gemini validates + enriches schema, stores survey |
| `PATCH` | `/api/surveys/<id>/deploy` | NGO dashboard | Transitions survey pending → active (NGO admin only) |
| `PATCH` | `/api/surveys/<id>/finish` | NGO dashboard | Transitions survey active → finished; locks submissions; no AI call |
| `POST` | `/api/surveys/<id>/submit` | Volunteer form | Validates, geofences, H3-indexes, stores response |
| `POST` | `/api/surveys/<id>/analyze` | NGO dashboard | Runs spatial engine + Gemini on a finished survey; retryable; returns 503 with `spatial_done: true` if Gemini fails |
| `GET` | `/api/surveys/<id>/map-data` | NGO dashboard heatmap | Returns raw lat/lng array for all responses |
| `GET` | `/api/anomalies` | NGO dashboard | All GridAnomaly rows with hex_center injected |
| `PATCH` | `/api/anomalies/hex/<hex_id>/status` | NGO dashboard | Bulk status update for all tags in a hex; dispatching requires `broadcast_radius_meters` + NGO admin role |
| `PATCH` | `/api/surveys/<id>/anomalies/hex/<hex_id>/status` | NGO dashboard | Survey-scoped hex status update; NGO admin only for all transitions |
| `POST` | `/api/volunteer/tasks/hex/<hex_id>/complete` | Volunteer app | Records volunteer field completion (`volunteer_resolved_by` + `volunteer_resolved_at`) for rows matching volunteer's skills only; does not change `GridAnomaly.status` |
| `GET` | `/api/me` | Both dashboards | Returns current user's profile + skills |
| `PATCH` | `/api/me` | Volunteer app | Updates volunteer skills |
| `GET` | `/api/volunteer/tasks` | Volunteer app | Cross-NGO `in_progress` anomalies filtered by volunteer location (within `broadcast_radius_meters`) + skill match; injects `volunteer_resolved_name` |
| `GET` | `/api/register/ngos` | Register page | Lists all NGOs for volunteer dropdown |
| `GET` | `/api/skills` | Register page | Lists all skill tags |

---

## 5. Configuration & Infrastructure

**Project name**: **Drishthi** (Sanskrit/Hindi for "vision/sight"). All `[App Name]` placeholders in `landing.html` and `register.html` have been replaced with Drishthi.

**Environment variables** (`.env`):
- `DATABASE_URL`: PostgreSQL connection string (PostGIS extension required)
- `TEST_DATABASE_URL`: Optional — test DB URL. If absent, `_test` is appended to `DATABASE_URL`'s DB name.
- `GEMINI_API_KEY`: Google Gemini API key (model: `gemini-2.5-flash-lite`)
- `GOOGLE_MAPS_API_KEY`: Maps JS API key (requires Maps, Visualization, Geometry libraries)
- `SECRET_KEY`: Flask session signing key — **required**; `create_app()` raises `RuntimeError` on startup if absent
- `CORS_ORIGINS`: Comma-separated allowed origins (default: `http://localhost:5000`). Set to the production domain in hosting environment.
- `REDIS_URL`: Upstash Redis `rediss://` URL for Flask-Limiter persistent storage
- `FLASK_DEBUG`: `true` enables Flask debug mode (default `false`). Gunicorn ignores this.

**Key dependencies**:
- `Flask` + `Flask-SQLAlchemy`: Web framework + ORM
- `GeoAlchemy2`: PostGIS geometry column types for SQLAlchemy
- `h3-py`: H3 hexagonal grid library (Uber H3)
- `NumPy`: Z-score statistics
- `google-genai`: Gemini API client (model: `gemini-2.5-flash-lite`; 60 s timeout via `HttpOptions`; 2× retry on 503/UNAVAILABLE)
- `Flask-Limiter`: Rate limiting on AI-backed endpoints only — `POST /api/surveys/publish` at 1/min. Storage backend: Upstash Redis via `app.config['RATELIMIT_STORAGE_URI']` (set inside `create_app()` after `load_dotenv()` to avoid module-level import ordering issues).
- `Flask-WTF` (`CSRFProtect`): CSRF token validation for all HTML form routes
- `Flask-CORS`: CORS restricted to `CORS_ORIGINS` env var
- `Werkzeug`: Password hashing
- `Gunicorn`: Production WSGI server (replaces Flask dev server)

**Public routes**:
- `/` — Public landing page (Drishthi). Visible to unauthenticated users.
- `/ngo` — NGO dashboard (requires `ngo_admin` session role).
- `/volunteer` — Volunteer dashboard (requires `volunteer` session role).
- `/login`, `/register` — Unified auth portal.

**Timezone policy**: All timestamps are stored as UTC. `SurveyResponse.created_at` uses `datetime.now(timezone.utc)` on the Python side. `Survey.created_at`, `GridAnomaly.created_at`, and `GridAnomaly.volunteer_resolved_at` use the `_utcnow()` helper (`models.py`) as the SQLAlchemy `default=` so that ORM inserts are always UTC regardless of the PostgreSQL server timezone (which may be non-UTC). The `server_default` fallback is retained for raw SQL inserts only.

**System tag single source of truth**:
Tag names and labels are defined once in `utils/tags.py` (Python) and `static/js/tags.js` (frontend). All validation (`VALID_SKILLS`), Gemini prompt construction (`SYSTEM_TAGS_PROMPT_LIST`), DB seeding (`Skill` table), and frontend rendering (`ALL_SKILLS`, `tagColor()`) import or load from these two files. Adding or renaming a tag requires editing only `utils/tags.py` and `static/js/tags.js`. Current taxonomy (10 tags): `water_issues`, `medical_issues`, `infrastructure_issues`, `economic_distress`, `education_issues`, `food_scarcity`, `shelter_issues`, `sanitation_issues`, `environment_issues`, `safety_issues`.

**Database schema evolution**: All schema changes use `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`. Tables are never dropped or recreated. Migration scripts live in the `migrations/` directory.
