"""Web Push Notification Service using pywebpush and VAPID authentication.

Handles:
- VAPID configuration checks & P-256 key generation (never exposes private key)
- Subscription persistence, device sanitization, and SHA-256 endpoint matching
- Structured GreenPulse AI mobile alert payload formatting
- Real push dispatch via pywebpush with explicit push-service HTTP acceptance checks
- Automatic cleanup/deactivation of expired (404/410) or persistently invalid subscriptions
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..models import AlertPreference, EnvironmentalAlert, PushSubscription
from ..utils import haversine_km, to_iso_utc, utc_now

try:
    from pywebpush import WebPushException, webpush

    PYWEBPUSH_AVAILABLE = True
except ImportError:  # pragma: no cover - graceful fallback when optional lib missing
    WebPushException = Exception  # type: ignore[assignment,misc]
    webpush = None
    PYWEBPUSH_AVAILABLE = False

logger = logging.getLogger("ecopulse.push")

SEVERITY_RANK: Dict[str, int] = {
    "LOW": 1,
    "MODERATE": 2,
    "HIGH": 3,
    "CRITICAL": 4,
}


def generate_vapid_keypair() -> Dict[str, str]:
    """Generate a NIST P-256 VAPID keypair encoded in unpadded base64url format."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    priv = ec.generate_private_key(ec.SECP256R1())
    pub_bytes = priv.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    priv_bytes = priv.private_numbers().private_value.to_bytes(32, "big")
    return {
        "public_key": base64.urlsafe_b64encode(pub_bytes).rstrip(b"=").decode("ascii"),
        "private_key": base64.urlsafe_b64encode(priv_bytes).rstrip(b"=").decode("ascii"),
    }


def endpoint_sha256_prefix(endpoint: str) -> str:
    """Hash push endpoint safely for client lookup without exposing subscription secrets."""
    return hashlib.sha256((endpoint or "").strip().encode("utf-8")).hexdigest()[:24]


def _redacted_endpoint_host(endpoint: str) -> str:
    try:
        parsed = urlparse(endpoint or "")
        return parsed.netloc or "push-endpoint"
    except Exception:
        return "push-endpoint"


def upsert_push_subscription(
    db: Session,
    *,
    endpoint: str,
    p256dh: str,
    auth: str,
    user_agent: Optional[str] = None,
    device_label: Optional[str] = None,
    location_name: Optional[str] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    notification_radius: float = 10.0,
    user_id: Optional[int] = None,
) -> PushSubscription:
    """Store or reactivate a browser Web Push subscription safely in SQLite."""
    now = utc_now()
    clean_ep = endpoint.strip()
    existing = (
        db.query(PushSubscription)
        .filter(PushSubscription.endpoint == clean_ep)
        .first()
    )
    if existing is not None:
        existing.p256dh = p256dh.strip()
        existing.auth = auth.strip()
        if user_agent:
            existing.user_agent = user_agent[:255]
        if device_label:
            existing.device_label = device_label[:120]
        if location_name is not None:
            existing.location_name = location_name[:160]
        if latitude is not None:
            existing.latitude = latitude
        if longitude is not None:
            existing.longitude = longitude
        existing.notification_radius = float(notification_radius or 10.0)
        if user_id is not None:
            existing.user_id = user_id
        existing.is_active = True
        existing.failure_count = 0
        existing.last_error = None
        existing.updated_at = now
        db.commit()
        db.refresh(existing)
        return existing

    sub = PushSubscription(
        user_id=user_id,
        endpoint=clean_ep,
        p256dh=p256dh.strip(),
        auth=auth.strip(),
        user_agent=user_agent[:255] if user_agent else None,
        device_label=(device_label or _infer_device_label(user_agent))[:120],
        location_name=location_name[:160] if location_name else None,
        latitude=latitude,
        longitude=longitude,
        notification_radius=float(notification_radius or 10.0),
        is_active=True,
        failure_count=0,
        created_at=now,
        updated_at=now,
    )
    db.add(sub)
    db.commit()
    db.refresh(sub)
    return sub


def _infer_device_label(user_agent: Optional[str]) -> str:
    ua = (user_agent or "").lower()
    if "iphone" in ua or "ipad" in ua:
        return "iPhone / iPad Safari PWA"
    if "android" in ua:
        return "Android Chrome / PWA"
    if "edg" in ua:
        return "Desktop Edge"
    if "firefox" in ua:
        return "Desktop Firefox"
    if "chrome" in ua:
        return "Desktop Chrome"
    return "Subscribed Web Device"


def deactivate_push_subscription(db: Session, endpoint: str) -> bool:
    """Deactivate a matching subscription endpoint without affecting other devices."""
    sub = (
        db.query(PushSubscription)
        .filter(PushSubscription.endpoint == endpoint.strip())
        .first()
    )
    if not sub:
        return False
    sub.is_active = False
    sub.updated_at = utc_now()
    db.commit()
    return True


def build_push_payload_for_alert(alert: EnvironmentalAlert) -> Dict[str, Any]:
    """Construct concise mobile notification payload for GreenPulse environmental alerts."""
    sev = str(alert.severity or "HIGH").upper()
    prefix = "[DEMO] " if alert.is_simulated else ""
    title = f"{prefix}GREENPULSE AI – {sev} ENVIRONMENTAL ALERT"
    short_expl = (alert.explanation or "").strip()
    if len(short_expl) > 200:
        short_expl = short_expl[:197].rstrip() + "..."
    action_text = (alert.recommended_action or "Monitor local conditions.").strip()
    if len(action_text) > 150:
        action_text = action_text[:147].rstrip() + "..."

    body = f"{alert.location_name}: {short_expl}"
    meta = alert.metadata_json or {}
    return {
        "title": title,
        "body": body,
        "action": action_text,
        "recommended_action": action_text,
        "severity": sev,
        "category": alert.category,
        "alert_type": alert.alert_type or "current_condition",
        "location_name": alert.location_name,
        "timestamp": to_iso_utc(alert.detected_at) or to_iso_utc(utc_now()),
        "risk_score": alert.risk_score,
        "horizon_hours": meta.get("horizon_hours"),
        "verification_status": alert.verification_status,
        "is_uncertain": bool(alert.is_uncertain),
        "is_simulated": bool(alert.is_simulated),
        "alert_id": alert.id,
        "tag": f"greenpulse-alert-{alert.id}",
        "icon": "/icons/icon-any.svg",
        "badge": "/icons/badge.svg",
        "url": f"/?tab=alerts&alertId={alert.id}",
    }


def build_test_push_payload() -> Dict[str, Any]:
    """Fixed verified payload for user device connectivity check."""
    return {
        "title": "GREENPULSE AI – DEVICE CONNECTED",
        "body": "GreenPulse AI is successfully connected to your phone!",
        "action": "Tap to inspect alerts and active early warnings.",
        "recommended_action": "Ensure notification permissions remain enabled in OS settings.",
        "severity": "LOW",
        "category": "system_test",
        "alert_type": "system_test",
        "location_name": "Subscribed Device",
        "timestamp": to_iso_utc(utc_now()),
        "alert_id": None,
        "tag": "greenpulse-test-ping",
        "icon": "/icons/icon-any.svg",
        "badge": "/icons/badge.svg",
        "url": "/?tab=alerts",
    }


def _extract_status_code(exc: Exception) -> Optional[int]:
    resp = getattr(exc, "response", None)
    if resp is None:
        return None
    return getattr(resp, "status_code", None)


def send_webpush_to_subscription(
    db: Session,
    sub: PushSubscription,
    payload: Dict[str, Any],
    *,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Deliver one Web Push message via pywebpush and require push-service HTTP acceptance."""
    cfg = settings or get_settings()
    if not PYWEBPUSH_AVAILABLE or webpush is None:
        return {
            "subscription_id": sub.id,
            "delivered": False,
            "expired": False,
            "status_code": None,
            "error": "pywebpush library is not installed on the server.",
        }
    if not cfg.vapid_configured:
        return {
            "subscription_id": sub.id,
            "delivered": False,
            "expired": False,
            "status_code": None,
            "error": "VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY / VAPID_SUBJECT are not configured.",
        }

    sub_info = {
        "endpoint": sub.endpoint,
        "keys": {
            "p256dh": sub.p256dh,
            "auth": sub.auth,
        },
    }
    encoded = json.dumps(payload)
    host = _redacted_endpoint_host(sub.endpoint)
    now = utc_now()

    try:
        resp = webpush(
            subscription_info=sub_info,
            data=encoded,
            vapid_private_key=cfg.vapid_private_key,
            vapid_claims={"sub": cfg.vapid_subject},
            timeout=8,
        )
        code = getattr(resp, "status_code", None)
        if code in (200, 201, 202):
            sub.last_success_at = now
            sub.last_error = None
            sub.failure_count = 0
            sub.updated_at = now
            return {
                "subscription_id": sub.id,
                "delivered": True,
                "expired": False,
                "status_code": code,
                "error": None,
            }

        sub.failure_count = int(sub.failure_count or 0) + 1
        sub.last_error = f"Unexpected push response status: {code}"
        sub.updated_at = now
        logger.warning("Push delivery unconfirmed for sub #%s (%s): status=%s", sub.id, host, code)
        return {
            "subscription_id": sub.id,
            "delivered": False,
            "expired": False,
            "status_code": code,
            "error": sub.last_error,
        }

    except WebPushException as exc:
        code = _extract_status_code(exc)
        is_gone = code in (404, 410)
        sub.failure_count = int(sub.failure_count or 0) + 1
        err_note = f"Push gateway rejected HTTP {code}" if code else "Push gateway delivery error"
        sub.last_error = err_note[:255]
        sub.updated_at = now
        if is_gone or sub.failure_count >= 5:
            sub.is_active = False
            logger.info("Deactivated expired/invalid push subscription #%s (%s, HTTP %s).", sub.id, host, code)
        else:
            logger.warning("Push delivery error for sub #%s (%s): HTTP %s", sub.id, host, code)
        return {
            "subscription_id": sub.id,
            "delivered": False,
            "expired": is_gone,
            "status_code": code,
            "error": err_note,
        }
    except Exception as exc:
        sub.failure_count = int(sub.failure_count or 0) + 1
        sub.last_error = f"Network/delivery failure ({type(exc).__name__})"
        sub.updated_at = now
        logger.warning("Push transport failure for sub #%s (%s): %s", sub.id, host, type(exc).__name__)
        return {
            "subscription_id": sub.id,
            "delivered": False,
            "expired": False,
            "status_code": None,
            "error": sub.last_error,
        }


def _subscription_matches_alert_scope(
    sub: PushSubscription,
    alert: EnvironmentalAlert,
    pref: Optional[AlertPreference],
) -> bool:
    """Enforce proximity and alert-location scope cleanly before dispatching a push."""
    if alert.is_simulated:
        return False
    if (
        sub.latitude is not None
        and sub.longitude is not None
        and alert.latitude is not None
        and alert.longitude is not None
    ):
        eff_radius = max(
            2.0,
            float(sub.notification_radius or 10.0),
            float(pref.notification_radius or 10.0) if pref else 10.0,
        )
        if haversine_km(sub.latitude, sub.longitude, alert.latitude, alert.longitude) > eff_radius:
            return False
    return True


def dispatch_push_for_alert(
    db: Session,
    alert: EnvironmentalAlert,
    *,
    pref: Optional[AlertPreference] = None,
) -> Dict[str, Any]:
    """Dispatch real Web Push alerts to matching active phone/browser subscriptions."""
    settings = get_settings()
    if not settings.vapid_configured or not PYWEBPUSH_AVAILABLE:
        return {"attempted": 0, "delivered": 0, "expired": 0, "failed": 0, "skipped_reason": "unconfigured"}

    if alert.is_simulated:
        return {"attempted": 0, "delivered": 0, "expired": 0, "failed": 0, "skipped_reason": "simulated_demo"}

    active_subs = (
        db.query(PushSubscription)
        .filter(PushSubscription.is_active.is_(True))
        .order_by(PushSubscription.updated_at.desc())
        .all()
    )
    if not active_subs:
        return {"attempted": 0, "delivered": 0, "expired": 0, "failed": 0, "skipped_reason": "no_subscriptions"}

    payload = build_push_payload_for_alert(alert)
    attempted = 0
    delivered = 0
    expired = 0
    failed = 0

    for sub in active_subs:
        if not _subscription_matches_alert_scope(sub, alert, pref):
            continue
        attempted += 1
        res = send_webpush_to_subscription(db, sub, payload, settings=settings)
        if res["delivered"]:
            delivered += 1
        elif res["expired"]:
            expired += 1
        else:
            failed += 1

    if attempted > 0:
        db.flush()

    return {
        "attempted": attempted,
        "delivered": delivered,
        "expired": expired,
        "failed": failed,
    }


def dispatch_payload_to_subscriptions(
    db: Session,
    subs: List[PushSubscription],
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """Deliver a prepared Web Push payload to an explicit list of subscriptions."""
    settings = get_settings()
    delivered = 0
    expired = 0
    failed = 0
    results: List[Dict[str, Any]] = []

    for sub in subs:
        res = send_webpush_to_subscription(db, sub, payload, settings=settings)
        results.append(res)
        if res["delivered"]:
            delivered += 1
        elif res["expired"]:
            expired += 1
        else:
            failed += 1

    db.commit()
    return {
        "attempted": len(subs),
        "delivered": delivered,
        "expired": expired,
        "failed": failed,
        "results": results,
    }
