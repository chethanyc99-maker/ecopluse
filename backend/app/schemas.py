"""Pydantic v2 request and response schemas with strict input validation."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import MetaData

HazardCategory = Literal[
    "waste_burning",
    "smoke",
    "dust_pollution",
    "stagnant_water",
    "flooding",
    "excessive_heat",
    "industrial_pollution",
    "other",
]
SeverityLevel = Literal["low", "moderate", "high", "critical"]
VerificationStatus = Literal["submitted", "pending", "under_review", "verified", "rejected", "resolved"]
AlertSeverity = Literal["LOW", "MODERATE", "HIGH", "CRITICAL"]
AlertType = Literal[
    "current_condition",
    "ai_anomaly",
    "predictive_warning",
    "community_report",
]
RiskCategoryOut = Literal["LOW", "MODERATE", "HIGH", "CRITICAL", "INSUFFICIENT_DATA"]
AlertStatus = Literal["active", "acknowledged", "resolved", "expired"]
DemoScenarioId = Literal[
    "normal",
    "pollution_spike",
    "extreme_heat",
    "waste_burning",
    "high_risk_alert",
    "fire_hotspot_observation",
    "stale_or_unavailable",
]


class HealthResponse(BaseModel):
    status: str
    app_name: str
    environment: str
    database_connected: bool
    ml_engine: Dict[str, Any]
    external_apis: Dict[str, Any]
    timestamp: datetime


class MeasurementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    station_id: Optional[int] = None
    location_name: str
    latitude: float
    longitude: float
    aqi: Optional[float] = None
    aqi_scale: str = "US AQI"
    cpcb_aqi: Optional[float] = None
    pm25: Optional[float] = None
    pm10: Optional[float] = None
    no2: Optional[float] = None
    so2: Optional[float] = None
    co_mg_m3: Optional[float] = None
    o3: Optional[float] = None
    nh3: Optional[float] = None
    precipitation_mm: Optional[float] = None
    temperature_c: Optional[float] = None
    humidity_pct: Optional[float] = None
    wind_speed_kmh: Optional[float] = None
    wind_direction_deg: Optional[float] = None
    apparent_temp_c: Optional[float] = None
    source: str
    observation_type: str = "modeled_analysis"
    is_simulated: bool
    demo_scenario: Optional[str] = None
    data_quality: str
    measured_at: datetime


class MonitoringStationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    external_id: str
    name: str
    source: str
    latitude: float
    longitude: float
    city: Optional[str] = None
    country: Optional[str] = None
    elevation_m: Optional[float] = None
    is_active: bool
    is_simulated: bool
    metadata_json: Optional[Dict[str, Any]] = None
    last_seen_at: datetime
    latest_measurement: Optional[MeasurementOut] = None


class HazardReportCreate(BaseModel):
    reporter_name: str = Field(default="Community Reporter", min_length=2, max_length=120)
    category: HazardCategory
    title: Optional[str] = Field(default=None, min_length=3, max_length=160)
    description: str = Field(..., min_length=10, max_length=2000)
    location_name: str = Field(..., min_length=2, max_length=160)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    severity: SeverityLevel = "moderate"
    observed_at: Optional[datetime] = None

    @field_validator("reporter_name", "description", "location_name", mode="before")
    @classmethod
    def clean_text(cls, value: object) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError("Field cannot be empty.")
        return text

    @field_validator("title", mode="before")
    @classmethod
    def clean_optional_title(cls, value: object) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned if cleaned else None


class HazardReportVerifyRequest(BaseModel):
    verification_status: VerificationStatus
    verified_by: str = Field(default="Environmental Duty Officer", min_length=2, max_length=120)
    verification_notes: Optional[str] = Field(default=None, max_length=1000)
    trigger_alert_if_verified: bool = True


class HazardReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    reporter_name: str
    category: str
    title: str
    description: str
    location_name: str
    latitude: float
    longitude: float
    severity: str
    image_path: Optional[str] = None
    verification_status: str
    verified_by: Optional[str] = None
    verification_notes: Optional[str] = None
    verified_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    resolution_notes: Optional[str] = None
    observed_at: Optional[datetime] = None
    is_potential_duplicate: bool = False
    duplicate_of_report_id: Optional[int] = None
    is_simulated: bool
    demo_scenario: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class AlertCreateRequest(BaseModel):
    title: str = Field(..., min_length=5, max_length=200)
    location_name: str = Field(..., min_length=2, max_length=160)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    severity: AlertSeverity = "HIGH"
    category: str = Field(default="air_quality_spike", min_length=2, max_length=64)
    alert_type: AlertType = "current_condition"
    explanation: str = Field(..., min_length=10, max_length=2000)
    recommended_action: str = Field(..., min_length=10, max_length=1000)
    source_type: str = Field(default="manual", max_length=48)
    data_source: Optional[str] = Field(default="Manual Duty Officer Dispatch", max_length=160)
    risk_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    metadata: Optional[Dict[str, Any]] = None

    @field_validator("title", "location_name", "explanation", "recommended_action", mode="before")
    @classmethod
    def clean_alert_text(cls, value: object) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError("Field cannot be empty.")
        return text


class AlertStatusUpdateRequest(BaseModel):
    status: AlertStatus


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    assessment_id: Optional[int] = None
    report_id: Optional[int] = None
    title: str
    location_name: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    distance_km: Optional[float] = None
    severity: str
    category: str
    alert_type: str = "current_condition"
    explanation: str
    description: Optional[str] = None
    recommended_action: str
    status: str
    source_type: str
    data_source: Optional[str] = None
    risk_score: Optional[float] = None
    metadata: Optional[Dict[str, Any]] = Field(
        default=None,
        validation_alias=AliasChoices("metadata_json", "metadata"),
    )
    verification_status: str = "unverified_preliminary"
    expires_at: Optional[datetime] = None
    is_uncertain: bool = False
    uncertainty_reason: Optional[str] = None
    is_simulated: bool
    demo_scenario: Optional[str] = None
    detected_at: datetime
    acknowledged_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None

    @field_validator("metadata", mode="before")
    @classmethod
    def ignore_sqlalchemy_metadata(cls, value: object) -> Optional[Dict[str, Any]]:
        if isinstance(value, MetaData):
            return None
        return value if isinstance(value, dict) or value is None else None


class AlertSummaryOut(BaseModel):
    mode: str
    scenario: Optional[str] = None
    total_alerts: int
    active_alerts: int
    acknowledged_alerts: int
    critical_alerts: int
    high_alerts: int
    moderate_alerts: int
    low_alerts: int
    resolved_alerts: int
    expired_alerts: int
    unread_notifications: int
    by_type: Dict[str, int] = Field(default_factory=dict)
    by_category: Dict[str, int] = Field(default_factory=dict)


class AlertEvaluateRequest(BaseModel):
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    location_name: Optional[str] = Field(default=None, max_length=160)
    radius_km: float = Field(default=10.0, ge=1.0, le=250.0)
    horizon_hours: Literal[1, 3, 6, 12, 24] = 6
    mode: Literal["live", "demo"] = "live"
    scenario: Optional[DemoScenarioId] = None
    refresh: bool = False


class UserNotificationOut(BaseModel):
    id: int
    alert_id: int
    user_id: Optional[int] = None
    is_read: bool
    read_at: Optional[datetime] = None
    delivery_channel: str = "in_app"
    created_at: datetime
    alert: AlertOut


class NotificationListOut(BaseModel):
    unread_count: int
    total: int
    notifications: List[UserNotificationOut] = Field(default_factory=list)


class MonitoredLocationItem(BaseModel):
    location_name: str = Field(..., min_length=2, max_length=160)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    radius_km: float = Field(default=10.0, ge=1.0, le=250.0)


class AlertPreferenceOut(BaseModel):
    id: int
    user_id: Optional[int] = None
    enabled: bool
    preferred_severity: AlertSeverity
    enabled_categories: List[str] = Field(default_factory=list)
    monitored_locations: List[MonitoredLocationItem] = Field(default_factory=list)
    notification_radius: float
    predictive_alerts_enabled: bool
    browser_notifications_enabled: bool
    email_notifications_enabled: bool
    email_transport_configured: bool = False
    updated_at: datetime


class AlertPreferenceUpdateRequest(BaseModel):
    enabled: Optional[bool] = None
    preferred_severity: Optional[AlertSeverity] = None
    enabled_categories: Optional[List[str]] = None
    monitored_locations: Optional[List[MonitoredLocationItem]] = None
    notification_radius: Optional[float] = Field(default=None, ge=1.0, le=250.0)
    predictive_alerts_enabled: Optional[bool] = None
    browser_notifications_enabled: Optional[bool] = None
    email_notifications_enabled: Optional[bool] = None


class ContributingFactorOut(BaseModel):
    factor: str
    severity: str
    current_value: str
    baseline_value: str
    contribution_points: float
    explanation: str


class RecommendationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Optional[int] = None
    target_audience: str
    hazard_type: str
    priority: str
    title: str
    action_text: str
    advisory_note: str
    is_simulated: bool = False


class AnalyzeRiskRequest(BaseModel):
    location_name: str = Field(default="Bengaluru", min_length=2, max_length=160)
    latitude: float = Field(default=12.9716, ge=-90.0, le=90.0)
    longitude: float = Field(default=77.5946, ge=-180.0, le=180.0)
    radius_km: float = Field(default=10.0, ge=1.0, le=250.0)
    aqi: Optional[float] = Field(default=None, ge=0.0, le=1000.0)
    pm25: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    pm10: Optional[float] = Field(default=None, ge=0.0, le=3000.0)
    temperature_c: Optional[float] = Field(default=None, ge=-60.0, le=70.0)
    humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    wind_speed_kmh: Optional[float] = Field(default=None, ge=0.0, le=300.0)
    wind_direction_deg: Optional[float] = Field(default=None, ge=0.0, le=360.0)
    apparent_temp_c: Optional[float] = Field(default=None, ge=-60.0, le=80.0)
    co_mg_m3: Optional[float] = Field(default=None, ge=0.0, le=200.0)
    precipitation_mm: Optional[float] = Field(default=None, ge=0.0, le=1000.0)
    precip_24h_mm: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    forecast_precip_24h_mm: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    weather_condition: Optional[str] = Field(default=None, max_length=120)
    use_latest_if_omitted: bool = True
    persist: bool = True
    auto_alert: bool = True
    include_evaluation: bool = False
    mode: Literal["live", "demo"] = "live"
    scenario: Optional[DemoScenarioId] = None


class HeuristicAssessmentOut(BaseModel):
    heuristic_score: Optional[float] = None
    heuristic_category: RiskCategoryOut
    aqi_pm25_spike_detected: bool
    heat_anomaly_detected: bool
    score_basis: str
    insufficient_evidence: bool = False


class DeviatingFeatureOut(BaseModel):
    feature: str
    observed: float
    baseline_mean: float
    z_score: float


class ExperimentalMLOutputOut(BaseModel):
    is_experimental: bool = True
    ml_active: bool
    algorithm: str
    model_version: Optional[str] = None
    dataset_hash: Optional[str] = None
    random_state: int
    training_samples: int
    trained_at: Optional[str] = None
    anomaly_flag: Optional[bool] = None
    raw_decision_score: Optional[float] = None
    normalized_anomaly_risk: Optional[float] = None
    top_deviating_features: List[DeviatingFeatureOut] = Field(default_factory=list)
    persistence: Optional[Dict[str, Any]] = None
    quality_filter: Optional[Dict[str, Any]] = None
    experimental_disclaimer: str
    evaluation: Optional[Dict[str, Any]] = None


class RiskAssessmentOut(BaseModel):
    id: Optional[int] = None
    location_name: str
    latitude: float
    longitude: float
    risk_score: Optional[float] = None
    risk_category: RiskCategoryOut
    insufficient_evidence: bool = False
    insufficiency_reason: Optional[str] = None
    heuristic_score: Optional[float] = None
    experimental_ml_score: Optional[float] = None
    domain_assessments: Dict[str, Any] = Field(default_factory=dict)
    heuristic_assessment: HeuristicAssessmentOut
    experimental_ml_output: ExperimentalMLOutputOut
    forecast_outlook: Dict[str, Any] = Field(default_factory=dict)
    aqi_pm25_spike_detected: bool
    heat_anomaly_detected: bool
    ml_anomaly_detected: bool
    anomaly_detected: bool
    anomaly_signals: List[str] = Field(default_factory=list)
    anomaly_score: Optional[float] = None
    anomaly_summary: Optional[str] = None
    model_mode: str
    model_status: str
    ml_trained: bool
    training_samples: int
    evaluation_disclaimer: str
    confidence: Dict[str, Any]
    evidence_quality: Dict[str, Any] = Field(default_factory=dict)
    contributing_factors: List[ContributingFactorOut]
    recommended_action: str
    recommendations: List[RecommendationOut]
    generated_alert: Optional[AlertOut] = None
    is_simulated: bool
    assessed_at: datetime


class AssistantQueryRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=600)
    location_name: Optional[str] = Field(default=None, max_length=160)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    mode: Literal["live", "demo"] = "live"
    scenario: Optional[DemoScenarioId] = None

    @field_validator("question", mode="before")
    @classmethod
    def clean_question(cls, value: object) -> str:
        text = str(value or "").strip()
        if len(text) < 2:
            raise ValueError("Question cannot be empty.")
        return text


class MLTrainRequest(BaseModel):
    mode: Literal["live", "demo"] = "live"
    scenario: Optional[DemoScenarioId] = None
    location_name: Optional[str] = Field(default=None, max_length=160)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    force_retrain: bool = True
    random_state: Optional[int] = Field(default=None, ge=0, le=100000)


class LabeledBenchmarkSample(BaseModel):
    measured_at: Optional[str] = None
    aqi: Optional[float] = Field(default=None, ge=0.0, le=1000.0)
    pm25: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    pm10: Optional[float] = Field(default=None, ge=0.0, le=3000.0)
    temperature_c: Optional[float] = Field(default=None, ge=-60.0, le=70.0)
    humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    wind_speed_kmh: Optional[float] = Field(default=None, ge=0.0, le=300.0)
    apparent_temp_c: Optional[float] = Field(default=None, ge=-60.0, le=80.0)
    is_anomaly: bool


class MLEvaluateLabeledRequest(BaseModel):
    mode: Literal["live", "demo"] = "live"
    scenario: Optional[DemoScenarioId] = None
    samples: List[LabeledBenchmarkSample] = Field(..., min_length=2)


class CPCBComputeRequest(BaseModel):
    pm25: Optional[float] = Field(default=None, ge=0.0)
    pm10: Optional[float] = Field(default=None, ge=0.0)
    no2: Optional[float] = Field(default=None, ge=0.0)
    so2: Optional[float] = Field(default=None, ge=0.0)
    co: Optional[float] = Field(default=None, ge=0.0)
    o3: Optional[float] = Field(default=None, ge=0.0)
    nh3: Optional[float] = Field(default=None, ge=0.0)
    pb: Optional[float] = Field(default=None, ge=0.0)
    sample_counts: Optional[Dict[str, int]] = None
    require_averaging_completeness: bool = True


class DemoScenarioSwitchRequest(BaseModel):
    scenario: DemoScenarioId
    location_name: Optional[str] = Field(default=None, max_length=160)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)


TravelModeType = Literal["driving", "walking", "cycling", "motorcycle", "public_transport"]


class TravelAnalyzeRequest(BaseModel):
    origin_lat: float = Field(..., ge=-90.0, le=90.0)
    origin_lon: float = Field(..., ge=-180.0, le=180.0)
    dest_lat: float = Field(..., ge=-90.0, le=90.0)
    dest_lon: float = Field(..., ge=-180.0, le=180.0)
    origin_name: Optional[str] = Field(default=None, max_length=160)
    dest_name: Optional[str] = Field(default=None, max_length=160)
    travel_mode: TravelModeType = "driving"
    departure_time: Optional[datetime] = None
    sample_interval_km: float = Field(default=2.0, ge=1.0, le=5.0)
    corridor_buffer_km: float = Field(default=15.0, ge=2.0, le=50.0)
    include_alternatives: bool = True
    firms_days: int = Field(default=2, ge=1, le=5)
    force_refresh: bool = False

    @field_validator("origin_name", "dest_name", mode="before")
    @classmethod
    def clean_optional_place_name(cls, value: object) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned if cleaned else None


PredictiveHorizonHours = Literal[1, 3, 6, 12, 24]


class PredictiveRiskSnapshotOut(BaseModel):
    risk_score: Optional[float] = None
    risk_category: str
    observation_type: str
    timestamp: Optional[str] = None
    aqi: Optional[float] = None
    pm25: Optional[float] = None
    pm10: Optional[float] = None
    temperature_c: Optional[float] = None
    humidity_pct: Optional[float] = None
    confidence_interval: Optional[Dict[str, Optional[float]]] = None


class PredictiveModelInfoOut(BaseModel):
    model_name: str
    model_version: str
    data_source: str
    prediction_method: str
    confidence: Optional[float] = None
    data_quality: str
    ml_trained: bool = False
    historical_samples: int = 0
    is_baseline_fallback: bool = False
    status_notice: Optional[str] = None
    holdout_evaluation: Optional[Dict[str, Any]] = None


class PredictiveRiskResponse(BaseModel):
    location: Dict[str, Any]
    prediction_timestamp: str
    target_timestamp: str
    horizon_hours: int
    mode: str
    is_simulated: bool
    scenario: Optional[str] = None
    current_risk: PredictiveRiskSnapshotOut
    predicted_risk: PredictiveRiskSnapshotOut
    indicator_forecasts: Dict[str, Any]
    risk_trend: str
    risk_delta: Optional[float] = None
    summary_statement: str
    contributing_factors: List[Dict[str, Any]] = Field(default_factory=list)
    recommendations: List[Dict[str, Any]] = Field(default_factory=list)
    timeline: List[Dict[str, Any]] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    freshness: Dict[str, Any] = Field(default_factory=dict)
    data_availability: Dict[str, Any] = Field(default_factory=dict)
    scoring_methodology: Dict[str, Any] = Field(default_factory=dict)
    model_information: PredictiveModelInfoOut
    prediction_record_id: Optional[int] = None
    verification_summary: Dict[str, Any] = Field(default_factory=dict)
    recent_predictions: List[Dict[str, Any]] = Field(default_factory=list)


class PushKeysIn(BaseModel):
    p256dh: str = Field(..., min_length=16, max_length=255)
    auth: str = Field(..., min_length=8, max_length=255)

    @field_validator("p256dh", "auth", mode="before")
    @classmethod
    def clean_push_key(cls, value: object) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError("Push encryption key cannot be empty.")
        return text


class PushSubscribeRequest(BaseModel):
    endpoint: str = Field(..., min_length=12, max_length=2000)
    keys: PushKeysIn
    device_label: Optional[str] = Field(default=None, max_length=120)
    location_name: Optional[str] = Field(default=None, max_length=160)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    notification_radius: float = Field(default=10.0, ge=1.0, le=250.0)
    user_id: Optional[int] = Field(default=None, ge=1)

    @field_validator("endpoint", mode="before")
    @classmethod
    def validate_endpoint_url(cls, value: object) -> str:
        ep = str(value or "").strip()
        if not (ep.startswith("https://") or ep.startswith("http://localhost") or ep.startswith("http://127.0.0.1")):
            raise ValueError("Push subscription endpoint must use HTTPS (or localhost for testing).")
        return ep


class PushUnsubscribeRequest(BaseModel):
    endpoint: str = Field(..., min_length=12, max_length=2000)


class PushTestRequest(BaseModel):
    endpoint: Optional[str] = Field(default=None, min_length=12, max_length=2000)


class PushSendRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=160)
    message: str = Field(..., min_length=5, max_length=600)
    severity: AlertSeverity = "HIGH"
    category: str = Field(default="air_pollution", max_length=64)
    location_name: Optional[str] = Field(default=None, max_length=160)
    action: Optional[str] = Field(default=None, max_length=300)
    url: str = Field(default="/?tab=alerts", max_length=200)


class PushDeviceOut(BaseModel):
    id: int
    device_label: Optional[str] = None
    location_name: Optional[str] = None
    notification_radius: float = 10.0
    is_active: bool
    last_success_at: Optional[datetime] = None
    last_error: Optional[str] = None
    created_at: datetime


class PushStatusResponse(BaseModel):
    vapid_configured: bool
    vapid_public_key: Optional[str] = None
    subject_configured: bool = False
    library_available: bool = False
    subscription_count: int = 0
    active_subscriptions: int = 0
    device_subscribed: bool = False
    devices: List[PushDeviceOut] = Field(default_factory=list)
