import os
from datetime import datetime, timezone
from typing import Literal
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from .risk import calculate_risk
from .store import init_db, create_report, list_reports

app = FastAPI(title="EcoPulse API", version="1.0.0",
              description="Environmental monitoring and community hazard reporting MVP")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)

@app.on_event("startup")
def startup():
    init_db()

class ReportIn(BaseModel):
    category: Literal["Waste burning", "Smoke", "Stagnant water", "Dust", "Other"]
    description: str = Field(min_length=8, max_length=600)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    severity: Literal["LOW", "MEDIUM", "HIGH"] = "MEDIUM"

DEMO = {
    "location": "Bengaluru demo region",
    "source_mode": "DEMO",
    "observed_at": datetime.now(timezone.utc).isoformat(),
    "aqi": 112,
    "pm25": 38.4,
    "pm10": 71.2,
    "temperature_c": 32.1,
    "humidity": 48,
    "wind_kmh": 9.4,
}

@app.get("/api/health")
def health():
    return {"status": "ok", "service": "EcoPulse API"}

@app.get("/api/dashboard")
async def dashboard(latitude: float = 12.9716, longitude: float = 77.5946):
    data = dict(DEMO)
    data["observed_at"] = datetime.now(timezone.utc).isoformat()
    # Optional live weather from Open-Meteo. AQI remains demo unless a verified
    # OpenAQ station integration is added; never silently label demo AQI as live.
    if os.getenv("LIVE_WEATHER", "false").lower() == "true":
        try:
            url = "https://api.open-meteo.com/v1/forecast"
            params = {
                "latitude": latitude, "longitude": longitude,
                "current": "temperature_2m,relative_humidity_2m,wind_speed_10m",
                "timezone": "UTC"
            }
            async with httpx.AsyncClient(timeout=5) as client:
                response = await client.get(url, params=params)
                response.raise_for_status()
                current = response.json().get("current", {})
                data.update({
                    "temperature_c": current.get("temperature_2m", data["temperature_c"]),
                    "humidity": current.get("relative_humidity_2m", data["humidity"]),
                    "wind_kmh": current.get("wind_speed_10m", data["wind_kmh"]),
                    "weather_source": "Open-Meteo",
                })
        except Exception:
            data["weather_note"] = "Live weather unavailable; demo fallback shown."
    risk = calculate_risk(data["aqi"], data["temperature_c"], data["pm25"])
    return {**data, "risk": risk, "disclaimer": "AQI/PM values are demo data unless a verified live source is explicitly shown."}

@app.get("/api/alerts")
def alerts():
    return [
        {"id": "A-101", "title": "Elevated particulate matter", "area": "Central monitoring zone",
         "level": "MODERATE", "detail": "Demo PM2.5 observation is above the platform's watch threshold.",
         "time": "Just now", "source_mode": "DEMO"},
        {"id": "A-102", "title": "Heat stress watch", "area": "South monitoring zone",
         "level": "HIGH", "detail": "Demo temperature scenario triggers a heat-risk watch.",
         "time": "12 min ago", "source_mode": "DEMO"},
    ]

@app.get("/api/reports")
def reports():
    return list_reports()

@app.post("/api/reports", status_code=201)
def submit_report(report: ReportIn):
    try:
        return create_report(report.model_dump())
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Could not save report") from exc

@app.post("/api/analyze")
def analyze(payload: dict):
    try:
        aqi = float(payload["aqi"])
        temp = float(payload["temperature_c"])
        pm25 = float(payload.get("pm25", 0))
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=422, detail="Provide numeric aqi and temperature_c; pm25 is optional.")
    if min(aqi, temp, pm25) < 0:
        raise HTTPException(status_code=422, detail="Measurements cannot be negative.")
    return calculate_risk(aqi, temp, pm25)
