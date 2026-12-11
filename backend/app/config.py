"""Application configuration loaded cleanly from environment variables."""

from functools import lru_cache
import os
from pathlib import Path
from typing import List, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

try:
    from dotenv import load_dotenv

    # Load backend/.env first so it takes priority over root .env without overriding OS env vars.
    load_dotenv(BACKEND_DIR / ".env", override=False)
    load_dotenv(PROJECT_ROOT / ".env", override=False)
except ImportError:
    pass


class Settings(BaseSettings):
    """Typed runtime settings for the EcoPulse backend."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "EcoPulse"
    app_env: str = "development"
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5174,http://127.0.0.1:5174,"
        "http://localhost:4173,http://127.0.0.1:4173,"
        "http://localhost:3000"
    )
    cors_origin_regex: str = ""
    frontend_url: str = ""
    serve_frontend: bool = False

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'ecopulse.db').as_posix()}"

    open_meteo_weather_url: str = "https://api.open-meteo.com/v1/forecast"
    open_meteo_air_quality_url: str = "https://air-quality-api.open-meteo.com/v1/air-quality"
    openaq_api_key: str = ""
    openaq_base_url: str = "https://api.openaq.org/v3"

    # Official CPCB data via data.gov.in OGD API (optional)
    data_gov_in_api_key: str = ""
    data_gov_in_cpcb_resource_id: str = "3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69"

    # NASA FIRMS Active Fire API (optional)
    nasa_firms_map_key: str = ""
    nasa_firms_source: str = "VIIRS_SNPP_NRT"

    stale_data_threshold_minutes: int = 180

    default_location_name: str = "Bengaluru"
    default_latitude: float = 12.9716
    default_longitude: float = 77.5946

    upload_dir: str = str(BACKEND_DIR / "uploads")
    ml_artifact_dir: str = str(BACKEND_DIR / "models_artifacts")
    ml_random_state: int = 42
    ml_contamination: float = 0.08
    ml_n_estimators: int = 150
    max_upload_size_mb: int = 5
    rate_limit_per_minute: int = 120
    write_rate_limit_per_minute: int = 30

    external_api_timeout_seconds: float = 10.0
    external_api_max_retries: int = 2
    external_api_retry_backoff_seconds: float = 0.4
    external_cache_ttl_seconds: int = 120

    # Configurable Early-Warning & Alert Thresholds
    aqi_alert_threshold: float = 150.0
    pm25_alert_threshold: float = 60.0
    pm10_alert_threshold: float = 150.0
    heat_alert_threshold_c: float = 40.0
    rain_flood_threshold_mm: float = 50.0
    alert_cooldown_minutes: int = 60
    alert_expiry_hours: int = 12

    # Optional AI Assistant LLM Credentials (never exposed to frontend; rule-based fallback works without keys)
    gemini_api_key: str = ""
    openai_api_key: str = ""

    @field_validator(
        "openaq_api_key",
        "data_gov_in_api_key",
        "nasa_firms_map_key",
        "gemini_api_key",
        "openai_api_key",
        mode="before",
    )
    @classmethod
    def strip_openaq_key(cls, value: object) -> str:
        return str(value).strip() if value is not None else ""

    @property
    def sqlalchemy_database_url(self) -> str:
        """Normalize Render postgres:// / postgresql:// URLs to SQLAlchemy's psycopg v3 driver."""
        url = (self.database_url or "").strip()
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url

    @property
    def cors_origins_list(self) -> List[str]:
        origins: List[str] = []
        raw_items = [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]
        if self.frontend_url.strip():
            raw_items.append(self.frontend_url.strip().rstrip("/"))
        render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
        if render_url:
            raw_items.append(render_url)
        for item in raw_items:
            normalized = (
                item
                if item.startswith("http://") or item.startswith("https://")
                else f"https://{item}"
            )
            if normalized not in origins:
                origins.append(normalized)
        return origins or ["http://localhost:5173", "http://127.0.0.1:5173"]

    @property
    def resolved_cors_origin_regex(self) -> Optional[str]:
        explicit = self.cors_origin_regex.strip()
        if explicit:
            return explicit
        is_render = (
            os.getenv("RENDER", "").strip().lower() == "true"
            or bool(os.getenv("RENDER_EXTERNAL_URL", "").strip())
            or bool(os.getenv("RENDER_SERVICE_ID", "").strip())
        )
        if is_render:
            return r"^https://[a-zA-Z0-9-]+\.onrender\.com$"
        return None

    @property
    def upload_path(self) -> Path:
        path = Path(self.upload_dir)
        if not path.is_absolute():
            path = BACKEND_DIR / path
        return path

    @property
    def ml_artifact_path(self) -> Path:
        path = Path(self.ml_artifact_dir)
        if not path.is_absolute():
            path = BACKEND_DIR / path
        return path

    @property
    def max_upload_bytes(self) -> int:
        return max(1, self.max_upload_size_mb) * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
