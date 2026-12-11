"""Initial database seeding for system user roles (never fabricates live telemetry)."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import User


def seed_initial_users(db: Session) -> None:
    """Create default citizen and responder accounts if missing."""
    defaults = [
        {
            "username": "community_observer",
            "email": "observer@ecopulse.local",
            "full_name": "Community Field Observer",
            "role": "citizen",
            "organization": "Neighborhood Watch",
        },
        {
            "username": "duty_responder",
            "email": "responder@ecopulse.local",
            "full_name": "Environmental Duty Officer",
            "role": "responder",
            "organization": "Municipal Environmental Response",
        },
    ]
    for item in defaults:
        exists = db.query(User).filter(User.username == item["username"]).first()
        if not exists:
            db.add(User(**item))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
