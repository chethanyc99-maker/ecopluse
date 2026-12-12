"""Shared pytest configuration ensuring isolated SQLite DB and ML artifacts across all test modules."""

import os
import shutil
import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_ROOT = TESTS_DIR.parent
for p in (str(TESTS_DIR), str(BACKEND_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

TEST_DB_PATH = BACKEND_ROOT / "test_ecopulse.db"
TEST_ARTIFACTS_DIR = BACKEND_ROOT / "test_artifacts"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["ML_ARTIFACT_DIR"] = str(TEST_ARTIFACTS_DIR)
os.environ["RATE_LIMIT_PER_MINUTE"] = "2000"
os.environ["WRITE_RATE_LIMIT_PER_MINUTE"] = "2000"

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.ml.pipeline import clear_bundle_cache  # noqa: E402
from app.services.external_apis import clear_firms_cache  # noqa: E402
from app.models import (  # noqa: E402
    AlertPreference,
    EnvironmentalAlert,
    EnvironmentalMeasurement,
    HazardReport,
    MonitoringStation,
    PushSubscription,
    Recommendation,
    RiskAssessment,
    RiskPrediction,
    UserNotification,
)


def reset_test_state() -> None:
    """Reset all test tables and ML artifact cache for order-independent tests."""
    clear_bundle_cache()
    clear_firms_cache()
    if TEST_ARTIFACTS_DIR.exists():
        shutil.rmtree(TEST_ARTIFACTS_DIR, ignore_errors=True)
    TEST_ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

    db = SessionLocal()
    try:
        db.query(PushSubscription).delete()
        db.query(UserNotification).delete()
        db.query(Recommendation).delete()
        db.query(EnvironmentalAlert).delete()
        db.query(AlertPreference).delete()
        db.query(RiskPrediction).delete()
        db.query(RiskAssessment).delete()
        db.query(HazardReport).delete()
        db.query(EnvironmentalMeasurement).delete()
        db.query(MonitoringStation).delete()
        db.commit()
    finally:
        db.close()


def pytest_sessionstart(session) -> None:
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()
    if TEST_ARTIFACTS_DIR.exists():
        shutil.rmtree(TEST_ARTIFACTS_DIR, ignore_errors=True)
    TEST_ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)


def pytest_sessionfinish(session, exitstatus) -> None:
    clear_bundle_cache()
    engine.dispose()
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()
    if TEST_ARTIFACTS_DIR.exists():
        shutil.rmtree(TEST_ARTIFACTS_DIR, ignore_errors=True)
