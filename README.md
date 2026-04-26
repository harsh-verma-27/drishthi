# Drishthi

> *Sanskrit/Hindi — "vision" or "sight"*

**Live demo**: [drishthi.onrender.com](https://drishthi.onrender.com) · **Source**: [github.com/harsh-verma-27/drishthi](https://github.com/harsh-verma-27/drishthi)

Drishthi is a field command center for NGOs. Volunteers submit GPS-tagged survey responses from the field; the platform figures out where the crisis is concentrated, writes a situation report, and routes the right volunteers to the right locations.

The problem it's solving isn't data collection — tools for that already exist. It's the gap between raw field data and knowing what to do with it. Most NGO survey platforms stop at "here is a spreadsheet of responses." Drishthi turns that into: *here are the 3 hexagonal grid cells with statistically anomalous water contamination signals, here is an AI-generated triage brief for each one, and here are the volunteers within 1 km who have water remediation skills.*

---

## How It Works

```
Volunteer submits GPS-tagged survey response
              ↓
      H3 hex cell assigned at submission
              ↓
   NGO admin finishes survey, triggers analysis
              ↓
   Spatial engine: Z-score anomaly detection across hex grid
              ↓
   Gemini writes situation report from anomaly payload
              ↓
   NGO dispatches tasks with radius + skill filters
              ↓
   Matching volunteers see the task in their field app
```

---

## What's Actually Interesting Here

### The Spatial Anomaly Engine

This is the core of the system. When analysis runs, responses are bucketed by their H3 hex cell (resolution 8, ~460 m edge length). For each system tag (water, medical, infrastructure, etc.), the engine computes a Z-score against the map-wide baseline:

```
Z = (hex_count − map_mean) / map_std
```

Cells at Z ≥ 1.0 are flagged as anomalous. The threshold is deliberately low — the goal is to surface emerging signals early, not wait for a statistically severe outbreak.

Two edge cases get special handling:

- **Cold start**: Hexes with fewer than 3 responses are dropped entirely. A single submission in an isolated cell isn't a signal — it's noise.
- **Zero-variance guard**: If every valid hex has the same crisis count (std = 0), Z-scores are undefined. This happens when a problem is everywhere — a map-wide outbreak. In that case the engine flags cells where the local rate exceeds 40% of that cell's total responses. It keeps working when the thing it's measuring is happening everywhere.

After flagging current anomalies, the engine enriches the AI payload with historical context: for each anomalous hex, it queries all GridAnomaly records from neighbouring cells (H3 k=3 ring, ~1.4 km radius) from other surveys in the past 6 months — plus any still-unresolved anomalies regardless of age. Gemini sees both the current pattern and whether the same cells have flagged before.

### Survey Schema Enrichment

NGO admins build surveys in a visual form builder. When they publish, Gemini doesn't just validate the schema — it injects two fields into every question:

- `system_tags`: which crisis category this question measures (`water_issues`, `medical_issues`, etc.)
- `triggers_anomaly_on`: the exact answer value that constitutes a crisis signal

This means the anomaly engine doesn't need any hardcoded knowledge of survey content. A survey about flood recovery and a survey about food security both feed the same detection pipeline because every question already knows what it's measuring.

### Resilience by Design

AI calls fail. The spatial engine commits `GridAnomaly` rows to the database **before** calling Gemini. If Gemini returns a 503, the spatial results are already persisted. The API returns `HTTP 503` with `{"spatial_done": true}` so the frontend can surface the anomaly map immediately and show a "retry" button for just the AI report. No data loss, no stuck state.

### Volunteer Matching

`GET /api/volunteer/tasks` doesn't return a generic task list. It filters server-side by:

1. The anomaly's `system_tag` must be in the volunteer's registered skill set
2. The volunteer's registered home location must fall within the dispatch radius set by the NGO admin

The result is that without any manual assignment, each volunteer sees only the crises they're physically near and specifically trained for. Task ordering boosts skill-matched tasks to the top within the same Z-score tier.

---

## Survey Lifecycle

```
pending → active → finished
```

- **pending**: Schema built and AI-enriched, not yet live
- **active**: Deployed to volunteers; geofenced submissions accepted
- **finished**: Locked; analysis available

Finishing a survey is instant — it just sets a flag. Analysis is a separate retryable operation. This matters because the original design coupled them: a Gemini failure on finish would leave the survey permanently stuck. The decoupled design means finish never fails and analysis can always be retried.

---

## Stack

| Layer | Technology |
|---|---|
| Backend | Flask, SQLAlchemy, Gunicorn |
| Database | PostgreSQL + PostGIS |
| Spatial | H3-py (hex indexing), GeoAlchemy2, NumPy |
| AI | Google Gemini 2.5 Flash Lite |
| Frontend | Alpine.js, Tailwind CSS, Google Maps JS API, Marked.js |
| Hosting | Render + Supabase + Upstash Redis |

---

## Running Locally

**Prerequisites**: Python 3.11+, PostgreSQL with PostGIS extension, Redis (or Upstash URL)

```bash
# Clone and set up environment
git clone https://github.com/harsh-verma-27/drishthi.git
cd drishthi
python -m venv venv
venv/Scripts/python.exe -m pip install -r requirements.txt   # Windows
# source venv/bin/activate && pip install -r requirements.txt  # Mac/Linux
```

**Create `.env`**:
```
DATABASE_URL=postgresql+psycopg2://user:password@localhost:5432/drishthi
SECRET_KEY=your-secret-key-here
GEMINI_API_KEY=your-gemini-key
GOOGLE_MAPS_API_KEY=your-maps-key
REDIS_URL=rediss://...   # Upstash URL, or omit for in-memory rate limiting
CORS_ORIGINS=http://localhost:5000
```

```bash
# Initialise database (creates all tables)
venv/Scripts/python.exe init_db.py

# Seed demo data (2 surveys, 1 NGO admin, 1 volunteer)
venv/Scripts/python.exe seed_survey.py

# Start server
venv/Scripts/python.exe app.py
```

Open `http://localhost:5000`. Demo credentials are printed by `seed_survey.py`.

---

## Demo Walkthrough

1. Log in as NGO admin → select a survey → **Deploy**
2. Select the now-active survey → **[DEV] Seed Field Data** (inserts 75 synthetic responses: 7 scatter hexes + 5 anomalous cluster hexes)
3. Click **Finish Survey** → then **Analyze**
4. The Urgent Needs panel populates with flagged hex cells. Click a hex to pan the map to it.
5. Click **Dispatch Team** → set radius → confirm
6. Log in as volunteer (`VOL-22009FFB`) → the dispatched task appears in the task inbox

---

## System Tags

Ten standardised crisis categories form the backbone of anomaly detection, skill matching, and AI enrichment. They are defined once in `utils/tags.py` (Python) and `static/js/tags.js` (frontend) — all other consumers derive from these two files.

`water_issues` · `medical_issues` · `infrastructure_issues` · `economic_distress` · `education_issues` · `food_scarcity` · `shelter_issues` · `sanitation_issues` · `environment_issues` · `safety_issues`

---

## Project Structure

```
├── app.py                    # Flask factory
├── models.py                 # ORM: User, Survey, SurveyResponse, GridAnomaly, Skill
├── routes/
│   ├── surveys.py            # Survey, analysis, and anomaly endpoints
│   ├── auth.py               # Login, register, DEV seed route
│   ├── volunteer.py          # Volunteer task and profile endpoints
│   └── ai_engine.py          # Gemini integration
├── services/
│   └── spatial_engine.py     # Z-score anomaly detection engine
├── utils/
│   ├── tags.py               # Single source of truth for system tag names
│   └── survey_templates.py   # Pre-built survey schemas
├── static/js/
│   ├── ngo_dashboard.js      # Alpine component for NGO dashboard
│   ├── volunteer_dashboard.js
│   └── tags.js               # Frontend tag colours and names
├── templates/
├── migrations/               # ALTER TABLE migration scripts
├── tests/
└── seed_survey.py
```

---

## What's Not Here Yet

- Push notifications when tasks are dispatched
- Offline-first PWA (currently uses localStorage queue as a partial workaround)
- Multi-language support for volunteer-facing screens
- Volunteer availability scheduling before dispatch
- Trend detection across surveys (currently each survey is analysed independently)
