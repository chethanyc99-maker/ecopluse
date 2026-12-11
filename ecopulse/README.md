# EcoPulse — Environmental Risk Intelligence

A hackathon MVP with a React/Vite dashboard, FastAPI backend, SQLite persistence,
citizen hazard reporting, a risk-scoring engine, map visualization, and optional
live weather/AQ data adapters.

## Requirements
- Node.js 20+
- Python 3.10+

## Run locally

### 1) Backend
```bash
cd backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
API docs: http://localhost:8000/docs

### 2) Frontend (new terminal)
```bash
cd frontend
npm install
npm run dev
```
Open http://localhost:5173

The app starts with clearly labeled demo observations so the dashboard works
even without API keys or external data access. The backend can optionally fetch
Open-Meteo data using `LIVE_WEATHER=true`.

## Team split
- Frontend: dashboard, map, reports form, responsive styling.
- Backend: API, SQLite reports, validation, deployment.
- Data/ML: risk model, anomaly detection, live data adapters, evaluation.
- Pitch/demo: test scenarios, impact story, slides, judge walkthrough.

## Important demo honesty
Demo observations are synthetic. Do not present them as live sensor readings.
Risk scores are heuristic decision-support indicators, not official health advice
or a substitute for government alerts. Verify all external data timestamps and
station locations before making public safety claims.

## Next sprint
1. Add user authentication and role-based admin access.
2. Store source, station ID, coordinates, timestamp and quality metadata for every measurement.
3. Add notification delivery (email/SMS/push) with user consent.
4. Train/evaluate an anomaly model on validated historical data; don't claim predictive accuracy without evaluation.
5. Deploy API + frontend and configure HTTPS, backups, rate limits and monitoring.
