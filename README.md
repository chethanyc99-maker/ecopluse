# EcoPulse — Smart Environmental Risk Intelligence Platform

**Tagline:** *Know the Air. Protect Tomorrow.*  
**Theme:** Smart Environmental Intelligence

EcoPulse is an end-to-end environmental intelligence, anomaly detection, hyperlocal GIS mapping, and early-warning platform designed to detect multi-domain environmental risks early and help citizens, communities, and municipal authorities make informed decisions.

---

## Problem Statement

Community environmental threats—such as sudden PM2.5 spikes, localized open waste burning, acute urban heatwaves, nearby wildfire/agricultural fires, drainage stagnation, and urban flash flooding—often escalate before official advisories reach local neighborhoods. Static dashboards frequently compound the problem by displaying opaque AQI averages without completeness validation, conflating modeled forecasts with physical sensor readings, hiding stale data, or surfacing unverified citizen posts without corroboration checks.

**EcoPulse solves this** by uniting live meteorological and air-quality APIs, strict Indian CPCB NAQI completeness validation, an 8-dimension data-quality engine, 5 independent domain risk engines, explainable Isolation Forest anomaly detection, interactive multi-layer GIS mapping, structured hazard reporting, and a grounded AI Assistant.

---

## System Architecture

```mermaid
flowchart TB
    subgraph External["External Environmental Sources"]
        OMW["Open-Meteo Weather & 5d Forecast"]
        OMAQ["Open-Meteo Air Quality (CAMS/ECMWF)"]
        OAQ["OpenAQ v3 Physical Stations"]
        CPCB["CPCB India CAAQMS (data.gov.in)"]
        FIRMS["NASA FIRMS VIIRS Fire Detections"]
        OSM["OpenStreetMap / Nominatim"]
    end

    subgraph Backend["FastAPI Backend (Python + SQLite / PostgreSQL-ready ORM)"]
        ING["external_apis.py (Bounded Retries + Caching)"]
        DQ["data_quality.py (8-Dimension Freshness & Validity)"]
        NAQI["cpcb_aqi.py (CPCB NAQI Breakpoints & Completeness)"]
        RE["risk_engine.py (5-Domain Risk + Alert Deduplication/Expiry)"]
        ML["pipeline.py & evaluation.py (IsolationForest + Z-Score Baseline)"]
        AI["assistant.py (Grounded Rule Engine + Optional Gemini LLM)"]
        DB[("SQLAlchemy ORM / SQLite\nStations, Measurements, Reports,\nRiskAssessments, Alerts, AnomalyRecords")]
    end

    subgraph Frontend["React 18 + Vite + Tailwind + Leaflet + Recharts"]
        OV["Overview & 5-Domain Control Center"]
        MON["Live Telemetry & 8-Dim Data Quality"]
        MAP["Hyperlocal GIS Map (8 Layers + Clustering + Search)"]
        AIE["AI Insights & Anomaly Log"]
        ALT["Alert Center (Expiry + Uncertainty Flags)"]
        REP["Citizen Reporting (Photo Upload + Moderation)"]
        ANA["Analytics & Multi-Location Comparison"]
        AST["Grounded EcoPulse AI Assistant & Settings"]
    end

    OMW & OMAQ & OAQ & CPCB & FIRMS --> ING
    ING --> DQ & NAQI
    DQ & NAQI --> RE
    RE <--> ML
    RE & ML <--> DB
    DB --> AI
    OSM --> MAP
    Backend <-->|REST / JSON| Frontend
```

---

## Key Features & Modules

1. **Overview Control Center**: Real-time & official CPCB NAQI cards, PM2.5, PM10, NO₂, SO₂, CO, O₃ pollutant breakdown, wind speed/direction, 5-day weather forecast strip, Forecast vs. Observed charts, Risk History, ground station details, API source matrix, and 5-Domain Risk scorecards (`INSUFFICIENT_DATA` refusal when telemetry is absent).
2. **Live Environmental Monitoring & 8-Dimension Data-Quality Engine**: Polls **Open-Meteo Weather**, **Open-Meteo Air Quality**, **OpenAQ v3**, **CPCB India (`data.gov.in`)**, and **NASA FIRMS** with bounded retry logic and 429/401 error classification. `data_quality.py` evaluates freshness (`Fresh` / `Delayed` / `Aging` / `Stale`), source availability, bounds validity, missing fields, unit normalization, station coordinates, station distance, and 24h historical completeness separately from risk scoring.
3. **Official Indian CPCB NAQI Engine**: Computes independent linear sub-indices for all 8 criteria pollutants (`PM2.5`, `PM10`, `NO2`, `SO2`, `CO`, `O3`, `NH3`, `Pb`), converts Open-Meteo `carbon_monoxide` (`µg/m³` → `mg/m³`), enforces `>= 3` valid pollutants (at least one of `PM2.5`/`PM10`) and averaging completeness (`>= 16/24h` and `>= 6/8h`), and withholds official AQI rather than guessing when unmet.
4. **5 Independent Risk Engines**: Separate explainable rule-based assessments for:
   - **Air Pollution Risk** (pollutants, spike deltas, wind speed & directional dispersion, industrial/dust reports)
   - **Extreme Heat Risk** (ambient + apparent heat index, thermal Z-score, humidity amplification, sustained heat duration)
   - **Fire & Smoke Risk** (NASA FIRMS proximity/FRP, combustion CO/PM ratio, smoke/burning reports — never equating satellite heat alone with confirmed waste burning)
   - **Water Stagnation Risk** (`stagnant_water` reports, high-RH evaporation suppression, calm residual ponding)
   - **Flood Hazard Risk** (acute rain intensity, 24h & forecast rainfall totals, storm weather codes, `flooding` reports)
5. **Scikit-Learn Anomaly Detection & Baseline Comparison**: Reproducible `IsolationForest` pipeline with historical quality filtering, consecutive-step persistence checks (`persistent_anomaly` vs `single_point_transient`), structured `AnomalyRecord` persistence in SQLite, comparison against a univariate Z-score statistical baseline, and `GET /api/ml/evaluate-reviewed` field evaluation against verified/rejected reports.
6. **Hyperlocal GIS Map**: Interactive **React Leaflet + OpenStreetMap** map with multi-select toggles across **AQ Stations**, **PM2.5/PM10**, **NASA FIRMS Fires**, **Smoke Reports**, **Waste Burning**, **Heat Zones (Est.)**, **Water Stagnation**, **Flood Reports**, and **Air Estimates (Est.)**, plus zoom-aware marker clustering, OpenStreetMap Nominatim location search, GPS lock, time filters (`1h`, `24h`, `7d`, `all`), dashed interpolated-estimate badges, and inline moderation.
7. **Citizen Reporting & Moderation**: Supports `waste_burning`, `smoke`, `dust_pollution`, `stagnant_water`, `flooding`, `industrial_pollution`, and `other`, optional `observed_at` timestamps, click-to-pin mini-map, magic-byte photo validation (`PNG`/`JPG`/`WEBP`, 5 MB max, UUID filenames), rapid exact-duplicate `409` protection + nearby corroboration flags, and `Submitted (Pending)` / `Under Review` / `Verified` / `Resolved` / `Rejected` workflow.
8. **Pollution Before You Go (Travel Risk Checker & Interactive Route Display)**: Pre-trip route corridor analyzer integrating **Google Routes API v2** (optional) or open **OSM OSRM** routing across `driving`, `walking`, `cycling`, `motorcycle`, and `public_transport` (when supported), interactive color-coded polyline segments (**Green/Yellow/Orange/Red/Grey** per documented US EPA AQI breakpoints, keeping unavailable data Grey), **Start** full-screen route navigation & live risk HUD (with optional live GPS `watchPosition` cursor tracking anchored to **Start Point A**), turn-by-turn directions (`steps`) with click-to-focus map navigation, collapsible Route Details panel & zoom controls, evidence-backed alternative route comparison (explaining why shortest may not be cleanest), corridor polyline resampling (`1–3 km`), batched **Open-Meteo Air Quality & Weather**, perpendicular route distance to **OpenAQ v3 / CPCB** physical monitoring stations, **NASA FIRMS** corridor scans (strictly labeled as unconfirmed satellite anomalies), clear separation between route-average exposure and worst peak section, and separate US AQI vs Indian CPCB NAQI reporting.
9. **Early-Warning Alert Engine**: Covers all 7 trigger types (sudden air spike, unusual PM2.5/PM10, extreme heat, nearby fire hotspot, repeated smoke reports, water stagnation, flood warning) with configurable thresholds, 60-min / 15-km deduplication, automatic expiration (`expires_at`), verification state, and explicit `Uncertain Data` caveats.
10. **Analytics & Location Comparison**: Hourly/daily trends, category distribution, historical anomaly counts, multi-location AQI/PM2.5 comparison, citizen report location distribution, and 7-day vs. 30-day aggregates.
11. **Grounded EcoPulse AI Assistant & Settings**: Interactive assistant backed strictly by telemetry and SQLite records (`POST /api/assistant/ask`) citing timestamps, sources, observation types, and caveats (with optional `GEMINI_API_KEY` synthesis and zero-key deterministic fallback), alongside a Settings page displaying non-secret API status, configurable thresholds, Demo Mode scenarios, and browser map/alert preferences.
12. **6 Controlled Hackathon Demo Scenarios**: *Normal Baseline*, *Sudden PM2.5 Surge*, *Extreme Heat*, *Nearby Fire Hotspot Observation*, *Citizen Waste Burning*, *Compound Multi-Hazard*, and *Data Source Stale/Unavailable*, isolated from live records.

---

## Technology Stack

- **Frontend**: React 18, Vite, Tailwind CSS, Lucide React icons, Recharts, Leaflet & React Leaflet, OpenStreetMap + Nominatim geocoding.
- **Backend**: Python 3.10+, FastAPI, Pydantic v2 (`pydantic-settings`), SQLAlchemy 2.0, `httpx`, `python-multipart`.
- **Database**: SQLite (MVP with automatic startup column migration `_migrate_sqlite_columns`); portable ORM schema designed for PostgreSQL via `DATABASE_URL`.
- **AI/ML**: Scikit-learn (`IsolationForest`, `StandardScaler`, `SimpleImputer`), Pandas, NumPy.

---

## Project Structure

```text
ecopulse-hackathon-starter/
├── .env.example
├── .gitignore
├── package.json
├── render.yaml
├── requirements.txt
├── README.md
├── backend/
│   ├── .env.example
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── security.py
│   │   ├── seed.py
│   │   ├── utils.py
│   │   ├── ml/
│   │   │   ├── risk_engine.py
│   │   │   ├── pipeline.py
│   │   │   └── evaluation.py
│   │   ├── routers/
│   │   │   ├── monitoring.py
│   │   │   ├── incidents.py
│   │   │   ├── ml.py
│   │   │   ├── assistant.py
│   │   │   └── travel.py
│   │   └── services/
│   │       ├── cpcb_aqi.py
│   │       ├── data_quality.py
│   │       ├── external_apis.py
│   │       ├── geo_service.py
│   │       ├── travel_service.py
│   │       ├── demo_service.py
│   │       └── recommendation_engine.py
│   └── tests/
│       ├── conftest.py
│       ├── test_api.py
│       ├── test_ml_pipeline.py
│       ├── test_upgrades.py
│       ├── test_dynamic_location.py
│       └── test_travel_risk.py
└── frontend/
    ├── .env.example
    ├── index.html
    ├── package.json
    ├── postcss.config.js
    ├── tailwind.config.js
    ├── vite.config.js
    └── src/
        ├── App.jsx
        ├── main.jsx
        ├── index.css
        ├── api/client.js
        ├── utils/formatters.js
        ├── components/
        │   ├── Layout.jsx
        │   ├── RiskGauge.jsx
        │   └── StatusViews.jsx
        └── pages/
            ├── OverviewPage.jsx
            ├── MonitoringPage.jsx
            ├── RiskMapPage.jsx
            ├── AiWarningPage.jsx
            ├── AlertsPage.jsx
            ├── ReportingPage.jsx
            ├── AnalyticsPage.jsx
            ├── TravelRiskPage.jsx
            ├── DataSourcesPage.jsx
            ├── RecommendationsPage.jsx
            ├── AssistantPage.jsx
            └── SettingsPage.jsx
```

---

## Environment Variables & API Configuration

Copy `backend/.env.example` to `backend/.env` (excluded from Git via `.gitignore`):

```bash
cp backend/.env.example backend/.env
```

- **`NASA_FIRMS_MAP_KEY`**: Free FIRMS `MAP_KEY` (<https://firms.modaps.eosdis.nasa.gov/api/map_key/>) defaulting to `VIIRS_NOAA20_NRT` (`2`-day window, Bengaluru bounding box `77.4,12.8,77.8,13.2`). Kept strictly in `backend/.env` and never exposed to the frontend.
- **`DEFAULT_LOCATION_NAME` / `DEFAULT_LATITUDE` / `DEFAULT_LONGITUDE`**: Initial default & demo region (`Bengaluru`, `12.9716`, `77.5946`).
- **`OPEN_METEO_WEATHER_URL` / `OPEN_METEO_AIR_QUALITY_URL`**: Work immediately with **no API key**.
- **`OPENAQ_API_KEY`**: Free OpenAQ v3 key (<https://explore.openaq.org/account>) for ground station monitors.
- **`DATA_GOV_IN_API_KEY`**: Free OGD Platform India key for CPCB CAAQMS stations (resource `3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69`).
- **`GOOGLE_ROUTES_API_KEY`** *(optional)*: Google Routes API v2 key enabling traffic-aware `TWO_WHEELER`, `DRIVE`, `WALK`, and `TRANSIT` (Public Transport) corridor geometry for **Pollution Before You Go**. When unset, EcoPulse automatically uses keyless **OpenStreetMap OSRM** routing for road and pedestrian routes (`public_transport` explicitly reports that `GOOGLE_ROUTES_API_KEY` is required).
- **`OSRM_BASE_URL`**: Defaults to `https://router.project-osrm.org`.
- **`GEMINI_API_KEY`**: Optional key to polish AI Assistant prose over grounded context; the grounded rule-based engine works offline with no LLM key.
- **`STALE_DATA_THRESHOLD_MINUTES`**: Default `180` minutes.
- **`AQI_ALERT_THRESHOLD`, `PM25_ALERT_THRESHOLD`, `PM10_ALERT_THRESHOLD`, `HEAT_ALERT_THRESHOLD_C`, `RAIN_FLOOD_THRESHOLD_MM`, `ALERT_COOLDOWN_MINUTES`, `ALERT_EXPIRY_HOURS`**: Configurable server alert thresholds.
- **`DATABASE_URL`**: Defaults to `sqlite:///./ecopulse.db`; set to `postgresql+psycopg://...` when migrating to PostgreSQL with Alembic.

---

## Installation, Startup & Testing

### Backend Setup

```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Interactive API documentation is served at `http://localhost:8000/api/docs`.

Run backend automated tests:

```bash
cd backend
pytest -v
```

### Frontend Setup & Production Build

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` requests to `http://127.0.0.1:8000`.

Build the frontend bundle:

```bash
cd frontend
npm run build
```

---

## Deploying to Render

EcoPulse includes a [render.yaml](render.yaml) Blueprint defining both services cleanly on Render's free tier:

1. **`ecopulse-api`** (`type: web`, `runtime: python`, `rootDir: backend`)
   - Build: `pip install -r requirements.txt`
   - Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Health check: `/api/health`
   - Supports Render PostgreSQL automatically (`postgres://` / `postgresql://` normalized to `postgresql+psycopg://`) or zero-config SQLite out of the box.
2. **`ecopulse-web`** (`type: web`, `runtime: static`, `rootDir: frontend`)
   - Build: `npm ci && npm run build`
   - Publish path: `dist`
   - Connects automatically via `VITE_API_BASE_URL` injected from `ecopulse-api`'s `RENDER_EXTERNAL_URL`.

### Connect & Deploy Steps on Render Dashboard

1. Push this repository to GitHub (make sure `.env` and `backend/.env` are **not** committed — `.gitignore` excludes them).
2. In **Render Dashboard**, click **New + -> Blueprint**, connect your repository, and Render detects `render.yaml`.
3. When prompted for secrets marked `sync: false`, enter `NASA_FIRMS_MAP_KEY` (and optional `OPENAQ_API_KEY`, `DATA_GOV_IN_API_KEY`, `GEMINI_API_KEY`).
4. Wait for `ecopulse-api` to finish deploying first so `RENDER_EXTERNAL_URL` is live. If `ecopulse-web` built before the backend URL resolved on the first Blueprint run, open `ecopulse-web` -> **Manual Deploy -> Clear build cache & deploy**.
5. Note on Render Free Tier: `ecopulse-api` spins down after 15 minutes of inactivity, so the first request after idle may take ~30–60s to wake up.

---

## Predictive Environmental Risk Intelligence

GreenPulse / EcoPulse includes a location-based **Predictive Environmental Risk Intelligence** module (`backend/app/ml/predictive_engine.py`, `backend/app/routers/predictive.py`, `frontend/src/pages/PredictiveRiskPage.jsx`) forecasting short-term environmental risk across **1H, 3H, 6H, 12H, and 24H** horizons.

### Methodology & Thresholds
- **Collinearity-Safe 0–100 Environmental Risk Score** (informational decision-support index, not an official or medically validated scale):
  - `0–20`: Low Risk
  - `21–40`: Moderate Risk
  - `41–60`: Elevated Risk
  - `61–80`: High Risk
  - `81–100`: Severe Risk
  - Particulates and AQI use a bounded max-envelope (`max(US AQI, PM2.5, PM10)`) + orthogonal gaseous modifier (`max 55 pts`); thermal stress uses `max(ambient °C, Steadman apparent °C)` once (`max 25 pts`); low-wind dispersion trap, spike momentum, and anomaly signals contribute up to `20 pts`.
- **Hybrid ML + Physical Forecast Engine**:
  - When `>= 12` clean persisted SQLite records and `>= 28` clean hourly time-series points exist, Scikit-learn `RandomForestRegressor` models predict horizon deltas using causal lags and cyclical time-of-day features, evaluated on a strict **75/25 chronological holdout split** (`MAE`, `RMSE`, and persistence comparison) before blending with Open-Meteo forecasts.
  - When historical data is insufficient, EcoPulse switches automatically to a weighted moving-average/trend baseline (`"Limited historical data – baseline estimate."`) and withholds uncalibrated confidence percentages.
  - Matured predictions persisted in SQLite (`risk_predictions`) are automatically reconciled against subsequent observations to track live prediction error (`actual_risk_score`, `prediction_error`).

### Manual Testing Guide (Predictive Risk)
1. Start backend (`cd backend && uvicorn app.main:app --reload`) and frontend (`cd frontend && npm.cmd run dev`).
2. Open **Predict AI** in the top navigation bar (or click **Predictive Outlook** on the Overview dashboard).
3. Switch look-ahead windows (**1H | 3H | 6H | 12H | 24H**) and verify the Predicted Risk Card, Historical-vs-Predicted timeline chart, Indicator Forecast provenance table, Risk Explanation reasons, and Leaflet map update cleanly.
4. Change locations via header search, GPS, or clicking directly on the Predictive Leaflet map; verify predictions remain strictly scoped to the chosen coordinates.
5. Switch to **Demo Mode -> Stale / Offline** to confirm `"Prediction currently unavailable."` is shown without fabricated numbers.

---

## Smart Environmental Alert & Early Warning System

GreenPulse / EcoPulse runs a centralized alert & early-warning architecture (`backend/app/services/alert_engine.py`, `backend/app/services/background_monitor.py`, `backend/app/routers/alerts.py`, `frontend/src/components/NotificationBell.jsx`, `frontend/src/pages/AlertsPage.jsx`, `frontend/public/sw.js`).

### Alert Types, Severity & Thresholds
- **Four Distinct Alert Types**:
  1. `current_condition`: Threshold/spike warnings for **US EPA AQI (0–500)** (with CPCB NAQI noted where eligible in India), PM2.5, PM10, gaseous pollutants (`NO2`, `SO2`, `O3`), extreme heat (`temperature_c` / `apparent_temp_c`), heavy rainfall/flood risk, and **NASA FIRMS** thermal anomalies (explicitly labeled as unconfirmed satellite detections, never auto-classified as confirmed fires).
  2. `ai_anomaly`: Isolation Forest / Z-score outlier alerts (`persistence` tracked via transient vs persistent status).
  3. `predictive_warning`: Forward risk escalation alerts (+1H to +24H) when the Predictive Risk Engine projects `>= 61/100` High/Severe risk or sharp upward surge (`>= +18 pts`), skipped strictly if telemetry is stale or unavailable.
  4. `community_report`: Geo-scoped citizen submissions (`[REPORTED - UNVERIFIED]` preliminary flag) that upgrade automatically upon moderator verification or close on rejection/resolution.
- **Severity Tiers**: `LOW` (Green), `MODERATE` (Yellow), `HIGH` (Orange), `CRITICAL` (Red), governed by configurable thresholds in `backend/app/config.py` / `.env`.
- **Cooldown Deduplication, Escalation & Expiry**: Active alerts within `ALERT_COOLDOWN_MINUTES` update occurrence counts cleanly unless severity escalates (`MODERATE -> HIGH -> CRITICAL`) or pollutant spikes surge sharply; expired alerts (`expires_at < now`) transition cleanly to `expired`.
- **Notification Delivery & User Preferences**: In-app Notification Bell (`unread_count`, `mark read`, `mark all read`), opt-in Service Worker browser notifications (`/sw.js`, permission requested strictly on user click in **Settings**), optional backend SMTP email (`SMTP_HOST`), and SQLite `alert_preferences` (severity, categories, radius km, monitored locations).

### Manual Testing Guide (Smart Alerts)
1. Start backend (`cd backend && uvicorn app.main:app --reload`) and frontend (`cd frontend && npm.cmd run dev`).
2. Switch to **Demo Mode -> Pollution Spike** or **Extreme Heat** and inspect the header **Notification Bell** badge and **Alerts** Notification Center (5 severity/status cards, category & severity filters, 30s auto-refresh, and **View Details** modal).
3. Submit a citizen hazard report on **Citizen Reports** -> confirm a `[REPORTED - UNVERIFIED]` proximity alert appears; verify it -> confirm upgrade to `Verified Citizen Report`.
4. Open **Risk Map** -> confirm severity-colored `Early Alerts` markers display with exact Haversine distance (`km`) from the selected point.
5. Open **Settings** -> customize minimum severity, categories, radius (`km`), pinned background locations, or click **Enable Phone Notifications** to authorize Web Push notifications.

---

## Real-Time Mobile Push Notifications & PWA

GreenPulse AI functions as an installable **Progressive Web App (PWA)** (`frontend/public/manifest.webmanifest`, `frontend/public/sw.js`, `frontend/public/offline.html`) paired with server-side **VAPID Web Push** (`pywebpush` in `backend/app/services/push_service.py` and `backend/app/routers/push.py`) so environmental alerts can reach Android and iPhone Home Screen web apps even when the tab is closed.

### Setup VAPID Keys & PWA Icons
Run the included zero-dependency helper script once inside `backend/`:
```bash
cd backend
pip install -r requirements.txt
python scripts/setup_pwa_and_vapid.py
```
This writes `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`, and `PUSH_ADMIN_TOKEN` into `backend/.env` (excluded from Git via `.gitignore`) and generates PNG icons alongside existing SVG assets.

### Mobile Installation & Verification Steps
1. **Android Chrome / PWA**: Open the HTTPS (or localhost dev) URL in Chrome -> tap browser menu **Install App** (or click **Install GreenPulse App (PWA)** in **Settings**) -> open **Settings** -> tap **Enable Phone Notifications** -> tap **SEND TEST NOTIFICATION**.
2. **iPhone / iPad Safari (iOS 16.4+)**: Open the HTTPS URL in Safari -> tap **Share → Add to Home Screen** -> launch **GreenPulse** from your Home Screen icon -> open **Settings** -> tap **Enable Phone Notifications** -> tap **SEND TEST NOTIFICATION**.
3. **Closed-Tab & Click Routing Check**: Close/minimize the PWA window, send an alert via **SEND TEST NOTIFICATION** (or `POST /api/alerts/evaluate`), tap the OS lock-screen/banner notification, and confirm GreenPulse AI launches directly into `Alerts`.

---

## Hackathon Demo Instructions

1. Start in **Live Data** mode to view real Open-Meteo telemetry, data freshness, data-quality breakdown, and API configuration posture in **Settings**.
2. Switch to **Demo Mode** in the header bar or **Settings** page and step through the controlled scenarios:
   - **`normal`**: Safe baseline (`~36 AQI`).
   - **`pollution_spike`**: Sudden PM2.5 surge (`108.5 µg/m³`), calm dispersion winds, statistical & Isolation Forest outlier flagging.
   - **`extreme_heat`**: Acute heat stress (`43.4°C`) & thermal risk zones.
   - **`fire_hotspot_observation`**: NASA FIRMS VIIRS thermal hotspots + smoke haze without falsely confirming open waste burning.
   - **`waste_burning`**: Localized citizen waste-burning & `Under Review` smoke reports on the GIS map.
   - **`high_risk_alert`**: Compound air + heat + FIRMS fires + `flooding` & `stagnant_water` incidents across all 5 risk domains.
   - **`stale_or_unavailable`**: Simulates API outages & stale (>6h) ground data, withholding official CPCB NAQI and displaying `INSUFFICIENT_DATA` honestly.
3. Open **EcoPulse AI Assistant**, ask *"Why is air pollution high here?"* or *"Which nearby areas have environmental reports?"*, and verify cited sources, timestamps, and provisional labels.

---

## REST API Reference

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Service, DB connectivity, ML status, and non-secret API config status |
| `POST` | `/api/aqi/cpcb` | Official CPCB NAQI breakpoint interpolation & completeness validator |
| `GET` | `/api/dashboard` | Unified overview payload (metrics, 5-domain risk, CPCB NAQI, 5d forecast, anomalies) |
| `GET` | `/api/environmental-data` | Live Open-Meteo, OpenAQ v3, CPCB, FIRMS telemetry + 8-dim data quality (or Demo) |
| `GET` | `/api/firms/status` | Verify `NASA_FIRMS_MAP_KEY` via official NASA FIRMS `mapkey_status` endpoint |
| `GET` | `/api/firms/detections` | Official NASA FIRMS Area CSV detections (`VIIRS_NOAA20_NRT`, Bengaluru `77.4,12.8,77.8,13.2`, 2d, cached) |
| `GET` | `/api/firms` | Legacy NASA FIRMS area CSV endpoint for bounding box or coordinates |
| `GET` | `/api/measurements` | Historical measurements from SQLite |
| `GET` | `/api/monitoring-stations` | Persisted station list and latest readings |
| `GET` | `/api/risk-map` | GIS map layers (`monitoring_station`, `pm_measurement`, `fire_hotspot`, `environmental_alert`, `predictive_risk`, reports, estimates) |
| `GET` | `/api/alerts` | Filterable alert feed (`status`, `severity`, `category`, `alert_type`, spatial proximity) |
| `GET` | `/api/alerts/summary` | Alert severity/status counts + unread notification badge counter |
| `GET` | `/api/alerts/nearby` | Proximity-sorted nearby environmental & citizen alerts with Haversine `distance_km` |
| `GET` | `/api/alerts/{id}` | Full alert detail payload including triggering readings & metadata |
| `POST` | `/api/alerts/evaluate` | Trigger an on-demand monitoring + predictive early-warning sweep |
| `POST` | `/api/alerts` | Dispatch manual alert |
| `PATCH` | `/api/alerts/{id}/status` | Acknowledge, resolve, reopen, or mark expired |
| `GET` | `/api/notifications` | In-app notification inbox & unread count |
| `POST` | `/api/notifications/{id}/read` | Mark notification read |
| `POST` | `/api/notifications/read-all` | Mark all unread notifications in active scope as read |
| `GET` / `PUT` | `/api/alert-preferences` | Read and persist notification severity, categories, monitored locations & radius |
| `GET` | `/api/push/status` | Inspect VAPID readiness (`vapid_public_key` only), active device count & subscription match |
| `POST` | `/api/push/subscribe` | Save browser/phone Web Push VAPID keys (`p256dh`, `auth`) cleanly in SQLite |
| `POST` | `/api/push/unsubscribe` | Deactivate a matching device push subscription endpoint |
| `POST` | `/api/push/test` | Send connectivity test ping to caller's subscribed device (`accepted_by_push_service`) |
| `POST` | `/api/push/send` | Protected broadcast dispatch requiring `X-Push-Admin-Token` (`PUSH_ADMIN_TOKEN`) |
| `GET` | `/api/reports` | Citizen reports with category, moderation status, date & search filters |
| `POST` | `/api/reports` | Submit hazard report (JSON / multipart image upload, duplicate checks) |
| `PATCH` | `/api/reports/{id}/verify` | Transition report status (`pending`, `under_review`, `verified`, `resolved`, `rejected`) |
| `GET` | `/api/analytics` | Time trends, category counts, anomaly counts, location comparisons |
| `POST` | `/api/analyze-risk` | Evaluate 5-domain risk, Isolation Forest + persistence, and store `AnomalyRecord` |
| `GET` | `/api/ml/status` | Reproducible Isolation Forest pipeline configuration & cached artifact metadata |
| `POST` | `/api/ml/train` | Reproducibly fit Isolation Forest on quality-filtered telemetry |
| `GET` | `/api/ml/evaluate` | Unsupervised stability, synthetic probes & statistical Z-score comparison |
| `GET` | `/api/ml/evaluate-reviewed` | Benchmark against reviewed `verified` vs `rejected` field reports |
| `POST` | `/api/ml/evaluate` | Supervised benchmark against caller-supplied labeled records |
| `GET` | `/api/ml/anomalies` | List persisted structured `AnomalyRecord` detections |
| `GET` | `/api/predictive-risk` | Location-based short-term predictive risk (`1H/3H/6H/12H/24H`) with explainable factors |
| `GET` | `/api/predictive-risk/comparison` | Side-by-side comparison across all 5 predictive horizons |
| `GET` | `/api/predictive-risk/history` | Persisted `risk_predictions` log and observation reconciliation error metrics |
| `POST` | `/api/assistant/ask` | Grounded AI Environmental Assistant Q&A |
| `GET` | `/api/settings/system` | Active non-secret thresholds, database backend & API configuration state |
| `POST` | `/api/travel/analyze` | Analyze route corridor exposure, stations, FIRMS, & alternatives before travel |
| `GET` | `/api/travel/route` | Obtain route polyline geometry, duration, distance & sampled waypoints |
| `GET` | `/api/travel/air-quality` | Batched Open-Meteo AQ + weather telemetry along corridor coordinates |
| `GET` | `/api/travel/nearby-stations` | Physical OpenAQ v3 & CPCB stations near route with perpendicular route distances |
| `GET` / `POST` | `/api/demo/scenarios`, `/api/demo/scenario` | Inspect and switch synthetic demo scenarios |
| `GET` | `/api/recommendations` | Fetch advisory guidance across air, heat, fire/smoke, stagnation, and flood |
| `GET` | `/api/auth/bootstrap-status` | Check non-secret setup posture (whether first admin exists & invite code status) |
| `POST` | `/api/auth/bootstrap-admin` | Initialize first passworded Administrator once on fresh DB (returns 403 once created) |
| `POST` | `/api/auth/register` / `/api/auth/login` | Register Citizen (or Authority with `AUTHORITY_INVITE_CODE`) and authenticate via HS256 JWT |
| `GET` / `POST` | `/api/auth/me` / `/api/auth/logout` | Return authenticated user/permissions profile or revoke active JWT token server-side |
| `GET` | `/api/authority/dashboard` | Role-protected command-center KPIs, activity log, AI warnings & team resolution performance |
| `GET` | `/api/authority/incidents` & `/{id}` | Filterable complaint queue & full investigation dossier (photo URL, map, AI triage, timeline) |
| `PUT` | `/api/authority/incidents/{id}/verify` | Authority verification (`verified`, `under_review`) or `rejected` (requires written reason) |
| `PUT` | `/api/authority/incidents/{id}/status` | Advance 7-step lifecycle (`submitted` -> `under_review` -> `verified` -> `assigned` -> `in_progress` -> `resolved` -> `closed`) |
| `POST` | `/api/authority/incidents/{id}/assign` & `/notes` | Dispatch Response Team with priority/instructions and record investigation/resolution notes |
| `GET` / `POST` | `/api/authority/teams` & `PATCH /{id}` | Manage municipal environmental response units & live workloads |
| `GET` | `/api/authority/map` & `/ai-intelligence` | Combined incident/FIRMS/station GIS map and transparent AI risk/anomaly intelligence |
| `GET` / `POST` | `/api/authority/alerts` & `/{id}/action` | Authority alert triage (`acknowledge`, `assign_follow_up`, `mark_investigated`, `resolve`) |
| `GET` | `/api/authority/analytics` & `/reports/export` | Database analytics (`by_category`, `by_severity`, `team_performance`) & real CSV / PDF exports |
| `GET` / `POST` / `PATCH` | `/api/authority/users` & `/audit-logs` | Administrator-only user/permission management and operational/security audit trail |

---

## Authority Management Dashboard

GreenPulse AI includes a role-protected **Authority Management Dashboard** (`backend/app/routers/auth.py`, `backend/app/routers/authority.py`, `backend/app/services/authority_service.py`, `backend/app/services/report_export.py`, `frontend/src/pages/AuthorityPortalPage.jsx`).

### Security & Role-Based Access Control (RBAC)
- **Three Roles**: `citizen`, `authority`, and `administrator`, backed by salted PBKDF2-HMAC-SHA256 password hashes (`hashlib.pbkdf2_hmac`), signed HS256 JWT tokens, server-side `RevokedToken` logout invalidation, and granular `AuthorityUser.permissions` enforcement (`verify_incidents`, `assign_teams`, `update_status`, `manage_alerts`, `manage_teams`, `export_reports`).
- **No Hardcoded Credentials**: Fresh deployments expose a one-time **First-Time Administrator Setup** (`POST /api/auth/bootstrap-admin`) in the **Authority Portal** login panel; once created, additional Authority Officers and Administrators are provisioned strictly by an authenticated Administrator inside **Accounts & Audit** (or with an explicit `AUTHORITY_INVITE_CODE` env var).
- **Backend Enforcement**: Citizens receive `HTTP 403` on all `/api/authority/*` endpoints; unauthenticated requests receive `HTTP 401`.

### How to Test the Authority Portal
1. Start the backend (`cd backend && uvicorn app.main:app --reload --port 8000`) and frontend (`cd frontend && npm.cmd run dev`).
2. Open **Authority Portal** from the top command bar (or mobile drawer):
   - On a fresh database, use **First-Time Admin Setup** to create your Administrator credentials (zero default passwords).
   - Sign out or register a **Citizen** account to verify the `403 Authorization Required` guard blocks Authority access, then sign back in as **Administrator** / **Authority**.
3. Submit a Citizen Hazard Report (with an optional photo) on **Reports**, then open it inside **Authority Portal → Citizen Complaints → Open** to verify/reject (with written justification), assign a **Response Team**, update the 7-step lifecycle (`Submitted` -> `Under Review` -> `Verified` -> `Assigned` -> `In Progress` -> `Resolved` -> `Closed`), inspect the **Hotspot Map**, triage **AI & Smart Alerts**, and export real **CSV / PDF** reports from **Reports & Export**.
4. Run automated backend tests:
   ```powershell
   pytest -v tests/test_authority_portal.py tests/test_api.py tests/test_smart_alerts.py
   ```

---

## Known Limitations & Future Plans

### Known Limitations
- **Data Access Dependencies**: Real-time physical CPCB stations (`DATA_GOV_IN_API_KEY`), OpenAQ v3 (`OPENAQ_API_KEY`), and NASA FIRMS (`NASA_FIRMS_MAP_KEY`) depend on free API keys; when unset, EcoPulse transparently falls back to Open-Meteo CAMS/ECMWF modeled analyses with explicit `Modeled Analysis` tags.
- **Data-Quality Heuristic**: The `0–100` Data Quality & Evidence score is a weighted completeness/freshness/distance heuristic and **not** a statistically calibrated confidence interval.
- **ML Evaluation Scope**: Synthetic stress probes verify anomaly sensitivity under artificial perturbations; empirical precision/recall metrics require pairing reviewed citizen hazard reports with concurrent monitoring data.
- **Public-Health Disclaimer**: Alerts and recommendations are informational tools supporting community situational awareness and do not substitute for IMD, CPCB, EPA, or municipal emergency alerts.

### Future Plans
- Add Alembic migration scripts and Docker Compose for PostgreSQL + PostGIS spatial indexing.
- Add push/webhook notification channels (Email/SMS/Slack) for subscribed municipal zones.
- Integrate verified river-gauge APIs and ward-level digital elevation data to sharpen hyperlocal flood inundation risk.
#   g o l d e n - d a w n  
 