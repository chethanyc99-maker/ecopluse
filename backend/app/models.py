"""SQLAlchemy ORM models for EcoPulse environmental intelligence platform."""

from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base
from .utils import utc_now


class User(Base):
    """Platform user (citizen reporter, responder, analyst, or administrator)."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(160), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="citizen")
    organization: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    hazard_reports: Mapped[List["HazardReport"]] = relationship(
        "HazardReport", back_populates="reporter"
    )


class MonitoringStation(Base):
    """Physical or API-referenced environmental monitoring station."""

    __tablename__ = "monitoring_stations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    external_id: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    city: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    country: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    elevation_m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    metadata_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    measurements: Mapped[List["EnvironmentalMeasurement"]] = relationship(
        "EnvironmentalMeasurement", back_populates="station", cascade="all, delete-orphan"
    )
    risk_assessments: Mapped[List["RiskAssessment"]] = relationship(
        "RiskAssessment", back_populates="station"
    )


class EnvironmentalMeasurement(Base):
    """Time-series air quality and meteorological measurement."""

    __tablename__ = "environmental_measurements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    station_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("monitoring_stations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    location_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    aqi: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    aqi_scale: Mapped[str] = mapped_column(String(32), nullable=False, default="US AQI")
    cpcb_aqi: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pm25: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pm10: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    no2: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    so2: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    co_mg_m3: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    o3: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    nh3: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    precipitation_mm: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    temperature_c: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    humidity_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    wind_speed_kmh: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    wind_direction_deg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    apparent_temp_c: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    observation_type: Mapped[str] = mapped_column(
        String(48), nullable=False, default="modeled_analysis"
    )
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    demo_scenario: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    data_quality: Mapped[str] = mapped_column(String(48), nullable=False, default="verified_api")
    measured_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    station: Mapped[Optional["MonitoringStation"]] = relationship(
        "MonitoringStation", back_populates="measurements"
    )
    risk_assessments: Mapped[List["RiskAssessment"]] = relationship(
        "RiskAssessment", back_populates="measurement"
    )


class HazardReport(Base):
    """Citizen-submitted localized environmental hazard report."""

    __tablename__ = "hazard_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    reporter_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reporter_name: Mapped[str] = mapped_column(String(120), nullable=False, default="Community Reporter")
    category: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    location_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(24), nullable=False, default="moderate", index=True)
    image_path: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending", index=True
    )
    verified_by: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    verification_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    resolution_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    observed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    is_potential_duplicate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    duplicate_of_report_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    demo_scenario: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    reporter: Mapped[Optional["User"]] = relationship("User", back_populates="hazard_reports")
    alerts: Mapped[List["EnvironmentalAlert"]] = relationship(
        "EnvironmentalAlert", back_populates="report"
    )


class RiskAssessment(Base):
    """Explainable AI/ML and rules-based environmental risk scoring assessment."""

    __tablename__ = "risk_assessments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    station_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("monitoring_stations.id", ondelete="SET NULL"), nullable=True
    )
    measurement_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("environmental_measurements.id", ondelete="SET NULL"), nullable=True
    )
    location_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    risk_score: Mapped[float] = mapped_column(Float, nullable=False)
    risk_category: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    anomaly_detected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    anomaly_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    anomaly_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    model_mode: Mapped[str] = mapped_column(String(64), nullable=False, default="rules_baseline")
    model_status: Mapped[str] = mapped_column(String(255), nullable=False)
    training_samples: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.7)
    data_quality_note: Mapped[str] = mapped_column(Text, nullable=False)
    contributing_factors_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    domain_scores_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    demo_scenario: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    assessed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now, index=True)

    station: Mapped[Optional["MonitoringStation"]] = relationship(
        "MonitoringStation", back_populates="risk_assessments"
    )
    measurement: Mapped[Optional["EnvironmentalMeasurement"]] = relationship(
        "EnvironmentalMeasurement", back_populates="risk_assessments"
    )
    alerts: Mapped[List["EnvironmentalAlert"]] = relationship(
        "EnvironmentalAlert", back_populates="assessment"
    )
    recommendations: Mapped[List["Recommendation"]] = relationship(
        "Recommendation", back_populates="assessment"
    )


class EnvironmentalAlert(Base):
    """Automated or manually dispatched early warning environmental alert."""

    __tablename__ = "environmental_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    assessment_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("risk_assessments.id", ondelete="SET NULL"), nullable=True
    )
    report_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("hazard_reports.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    location_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    severity: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="air_quality_spike")
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active", index=True)
    alert_type: Mapped[str] = mapped_column(
        String(48), nullable=False, default="current_condition", index=True
    )
    source_type: Mapped[str] = mapped_column(
        String(48), nullable=False, default="automated_threshold"
    )
    data_source: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    risk_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    metadata_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unverified_preliminary"
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    is_uncertain: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    uncertainty_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    demo_scenario: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now, index=True)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    @property
    def description(self) -> str:
        return self.explanation

    assessment: Mapped[Optional["RiskAssessment"]] = relationship(
        "RiskAssessment", back_populates="alerts"
    )
    report: Mapped[Optional["HazardReport"]] = relationship(
        "HazardReport", back_populates="alerts"
    )
    recommendations: Mapped[List["Recommendation"]] = relationship(
        "Recommendation", back_populates="alert"
    )
    notifications: Mapped[List["UserNotification"]] = relationship(
        "UserNotification", back_populates="alert", cascade="all, delete-orphan"
    )


class Recommendation(Base):
    """Proportionate actionable guidance for communities and authorities."""

    __tablename__ = "recommendations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    assessment_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("risk_assessments.id", ondelete="SET NULL"), nullable=True
    )
    alert_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("environmental_alerts.id", ondelete="SET NULL"), nullable=True
    )
    target_audience: Mapped[str] = mapped_column(String(48), nullable=False, default="community")
    hazard_type: Mapped[str] = mapped_column(String(48), nullable=False, default="general")
    priority: Mapped[str] = mapped_column(String(24), nullable=False, default="moderate")
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    action_text: Mapped[str] = mapped_column(Text, nullable=False)
    advisory_note: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=(
            "Guidance is proportionate to currently observed data and supplements — "
            "never replaces — official local public-health advisories."
        ),
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    demo_scenario: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    assessment: Mapped[Optional["RiskAssessment"]] = relationship(
        "RiskAssessment", back_populates="recommendations"
    )
    alert: Mapped[Optional["EnvironmentalAlert"]] = relationship(
        "EnvironmentalAlert", back_populates="recommendations"
    )


class AnomalyRecord(Base):
    """Persisted multivariate or single-variable anomaly record for longitudinal tracking."""

    __tablename__ = "anomaly_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    assessment_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("risk_assessments.id", ondelete="SET NULL"), nullable=True
    )
    location_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    variable_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    previous_baseline: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    current_reading: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    deviation_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    z_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    severity: Mapped[str] = mapped_column(String(24), nullable=False, default="MODERATE")
    detector_type: Mapped[str] = mapped_column(String(48), nullable=False, default="isolation_forest")
    persistence_status: Mapped[str] = mapped_column(String(32), nullable=False, default="single_point_transient")
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    supporting_evidence_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    demo_scenario: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now, index=True)


class RiskPrediction(Base):
    """Persisted short-term environmental risk forecast & post-horizon verification record."""

    __tablename__ = "risk_predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    location_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    prediction_timestamp: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, index=True
    )
    target_timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    horizon_hours: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    current_risk_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    predicted_risk_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    risk_category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    risk_trend: Mapped[str] = mapped_column(String(32), nullable=False, default="stable")
    model_name: Mapped[str] = mapped_column(String(96), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    prediction_method: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    data_quality: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    actual_risk_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    actual_aqi: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    prediction_error: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    input_references_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    demo_scenario: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)


class UserNotification(Base):
    """Per-alert notification item tracking unread/read state and delivery channel."""

    __tablename__ = "user_notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    alert_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("environmental_alerts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    delivery_channel: Mapped[str] = mapped_column(String(32), nullable=False, default="in_app")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, index=True
    )

    alert: Mapped["EnvironmentalAlert"] = relationship(
        "EnvironmentalAlert", back_populates="notifications"
    )


class AlertPreference(Base):
    """Persisted user or workspace alert & early-warning notification preferences."""

    __tablename__ = "alert_preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    preferred_severity: Mapped[str] = mapped_column(String(24), nullable=False, default="MODERATE")
    enabled_categories: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    monitored_locations_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    notification_radius: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    predictive_alerts_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    browser_notifications_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    email_notifications_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)


class PushSubscription(Base):
    """Web Push API device subscription (VAPID P-256 / auth secrets kept strictly server-side)."""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    endpoint: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    p256dh: Mapped[str] = mapped_column(String(255), nullable=False)
    auth: Mapped[str] = mapped_column(String(255), nullable=False)
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    device_label: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    location_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    notification_radius: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    last_success_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
