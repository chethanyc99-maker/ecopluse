"""SQLite & SQLAlchemy database engine, session factory, and initialization."""

from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

settings = get_settings()

db_url = settings.sqlalchemy_database_url
is_sqlite = db_url.startswith("sqlite")
connect_args = {"check_same_thread": False, "timeout": 30.0} if is_sqlite else {}

engine = create_engine(
    db_url,
    connect_args=connect_args,
    pool_pre_ping=True,
    future=True,
)

if is_sqlite:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


class Base(DeclarativeBase):
    """Base declarative class for all EcoPulse ORM models."""


def get_db() -> Generator[Session, None, None]:
    """Yield a managed database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _migrate_sqlite_columns() -> None:
    """Safely add newly introduced columns on existing SQLite databases."""
    if not is_sqlite:
        return
    migrations = {
        "environmental_measurements": [
            ("cpcb_aqi", "FLOAT"),
            ("no2", "FLOAT"),
            ("so2", "FLOAT"),
            ("co_mg_m3", "FLOAT"),
            ("o3", "FLOAT"),
            ("nh3", "FLOAT"),
            ("precipitation_mm", "FLOAT"),
            ("wind_direction_deg", "FLOAT"),
            ("observation_type", "VARCHAR(48) DEFAULT 'modeled_analysis'"),
        ],
        "hazard_reports": [
            ("resolved_at", "DATETIME"),
            ("resolution_notes", "TEXT"),
            ("observed_at", "DATETIME"),
            ("is_potential_duplicate", "BOOLEAN DEFAULT 0"),
            ("duplicate_of_report_id", "INTEGER"),
        ],
        "risk_assessments": [
            ("domain_scores_json", "JSON"),
        ],
        "environmental_alerts": [
            ("alert_type", "VARCHAR(48) DEFAULT 'current_condition'"),
            ("data_source", "VARCHAR(160)"),
            ("risk_score", "FLOAT"),
            ("metadata_json", "JSON"),
            ("verification_status", "VARCHAR(32) DEFAULT 'unverified_preliminary'"),
            ("expires_at", "DATETIME"),
            ("is_uncertain", "BOOLEAN DEFAULT 0"),
            ("uncertainty_reason", "TEXT"),
        ],
    }
    with engine.begin() as conn:
        for table_name, cols in migrations.items():
            existing_rows = conn.execute(text(f"PRAGMA table_info({table_name});")).fetchall()
            existing_cols = {row[1] for row in existing_rows}
            for col_name, col_def in cols:
                if col_name not in existing_cols:
                    conn.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def};")
                    )


def init_db() -> None:
    """Create all tables if they do not already exist and migrate new columns."""
    from . import models  # noqa: F401 - register ORM models before create_all

    Base.metadata.create_all(bind=engine)
    _migrate_sqlite_columns()
