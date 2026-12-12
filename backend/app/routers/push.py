"""Protected FastAPI routes for Web Push VAPID subscriptions, status, testing, and dispatch."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import PushSubscription
from ..schemas import (
    PushDeviceOut,
    PushSendRequest,
    PushStatusResponse,
    PushSubscribeRequest,
    PushTestRequest,
    PushUnsubscribeRequest,
)
from ..security import (
    enforce_push_rate_limit,
    enforce_read_rate_limit,
    enforce_write_rate_limit,
    verify_push_admin_token,
)
from ..services.push_service import (
    PYWEBPUSH_AVAILABLE,
    build_test_push_payload,
    deactivate_push_subscription,
    dispatch_payload_to_subscriptions,
    endpoint_sha256_prefix,
    upsert_push_subscription,
)
from ..utils import to_iso_utc, utc_now

router = APIRouter(prefix="/push", tags=["Mobile Web Push Notifications"])


@router.get(
    "/status",
    response_model=PushStatusResponse,
    dependencies=[Depends(enforce_read_rate_limit)],
)
def get_push_status(
    endpoint_hash: Optional[str] = Query(default=None, max_length=64),
    db: Session = Depends(get_db),
) -> PushStatusResponse:
    """Return non-secret VAPID public key, active device count, and caller device match status."""
    settings = get_settings()
    all_subs = db.query(PushSubscription).order_by(PushSubscription.updated_at.desc()).all()
    active_subs = [s for s in all_subs if s.is_active]

    matched_device = False
    if endpoint_hash:
        clean_hash = endpoint_hash.strip().lower()
        matched_device = any(
            endpoint_sha256_prefix(s.endpoint) == clean_hash for s in active_subs
        )

    devices: List[PushDeviceOut] = [
        PushDeviceOut(
            id=s.id,
            device_label=s.device_label,
            location_name=s.location_name,
            notification_radius=float(s.notification_radius or 10.0),
            is_active=bool(s.is_active),
            last_success_at=s.last_success_at,
            last_error=s.last_error,
            created_at=s.created_at,
        )
        for s in active_subs[:25]
    ]

    return PushStatusResponse(
        vapid_configured=settings.vapid_configured,
        vapid_public_key=settings.vapid_public_key if settings.vapid_configured else None,
        subject_configured=bool(settings.vapid_subject),
        library_available=PYWEBPUSH_AVAILABLE,
        subscription_count=len(all_subs),
        active_subscriptions=len(active_subs),
        device_subscribed=matched_device,
        devices=devices,
    )


@router.post(
    "/subscribe",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_write_rate_limit)],
)
def subscribe_push_device(
    payload: PushSubscribeRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Register or update a browser Web Push subscription securely in SQLite."""
    user_agent = request.headers.get("user-agent")
    sub = upsert_push_subscription(
        db,
        endpoint=payload.endpoint,
        p256dh=payload.keys.p256dh,
        auth=payload.keys.auth,
        user_agent=user_agent,
        device_label=payload.device_label,
        location_name=payload.location_name,
        latitude=payload.latitude,
        longitude=payload.longitude,
        notification_radius=payload.notification_radius,
        user_id=payload.user_id,
    )
    return {
        "subscribed": True,
        "id": sub.id,
        "device_label": sub.device_label,
        "location_name": sub.location_name,
        "notification_radius": sub.notification_radius,
        "is_active": sub.is_active,
        "endpoint_hash": endpoint_sha256_prefix(sub.endpoint),
    }


@router.post(
    "/unsubscribe",
    dependencies=[Depends(enforce_write_rate_limit)],
)
def unsubscribe_push_device(
    payload: PushUnsubscribeRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Deactivate the matching device push subscription."""
    removed = deactivate_push_subscription(db, payload.endpoint)
    return {
        "unsubscribed": removed,
        "message": (
            "Device push notifications disabled."
            if removed
            else "No active subscription found matching this device endpoint."
        ),
    }


@router.post(
    "/test",
    dependencies=[Depends(enforce_push_rate_limit)],
)
def send_test_push_notification(
    payload: PushTestRequest,
    x_push_admin_token: Optional[str] = Header(default=None, alias="X-Push-Admin-Token"),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Send the fixed GreenPulse connectivity ping strictly to the caller's subscribed device or with admin token."""
    settings = get_settings()
    if not PYWEBPUSH_AVAILABLE:
        raise HTTPException(
            status_code=503,
            detail="pywebpush is unavailable on the server. Install pywebpush to send Web Push messages.",
        )
    if not settings.vapid_configured:
        raise HTTPException(
            status_code=503,
            detail="VAPID keys are not configured. Set VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, and VAPID_SUBJECT in backend/.env.",
        )

    is_admin = False
    if settings.push_admin_token:
        try:
            verify_push_admin_token(x_push_admin_token, authorization)
            is_admin = True
        except HTTPException:
            is_admin = False

    targets: List[PushSubscription] = []
    if payload.endpoint:
        sub = (
            db.query(PushSubscription)
            .filter(
                PushSubscription.endpoint == payload.endpoint.strip(),
                PushSubscription.is_active.is_(True),
            )
            .first()
        )
        if not sub:
            raise HTTPException(
                status_code=404,
                detail="This device does not have an active push subscription on the server.",
            )
        targets = [sub]
    elif is_admin or settings.app_env.lower() == "development":
        targets = (
            db.query(PushSubscription)
            .filter(PushSubscription.is_active.is_(True))
            .order_by(PushSubscription.updated_at.desc())
            .limit(10)
            .all()
        )
    else:
        raise HTTPException(
            status_code=403,
            detail="Provide your device push endpoint or X-Push-Admin-Token to run a push delivery test.",
        )

    if not targets:
        raise HTTPException(
            status_code=404,
            detail="No active subscribed phone/browser devices found.",
        )

    summary = dispatch_payload_to_subscriptions(db, targets, build_test_push_payload())
    accepted = summary["delivered"] > 0
    return {
        "accepted_by_push_service": accepted,
        "attempted": summary["attempted"],
        "delivered": summary["delivered"],
        "expired_cleaned": summary["expired"],
        "failed": summary["failed"],
        "message": (
            f"Push service accepted notification for {summary['delivered']} device(s). Actual screen display still depends on OS permissions and connectivity."
            if accepted
            else (summary["results"][0].get("error") or "Push gateway did not accept delivery.")
        ),
    }


@router.post(
    "/send",
    dependencies=[Depends(enforce_push_rate_limit), Depends(verify_push_admin_token)],
)
def send_authorized_broadcast_push(
    payload: PushSendRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Protected broadcast endpoint requiring PUSH_ADMIN_TOKEN to dispatch push messages."""
    settings = get_settings()
    if not settings.vapid_configured or not PYWEBPUSH_AVAILABLE:
        raise HTTPException(
            status_code=503,
            detail="Server Web Push delivery requires pywebpush and configured VAPID keys.",
        )
    active_subs = (
        db.query(PushSubscription)
        .filter(PushSubscription.is_active.is_(True))
        .all()
    )
    if not active_subs:
        return {
            "accepted_by_push_service": False,
            "attempted": 0,
            "delivered": 0,
            "message": "No active push subscriptions available.",
        }

    push_body = {
        "title": payload.title.strip(),
        "body": (
            f"{payload.location_name}: {payload.message.strip()}"
            if payload.location_name
            else payload.message.strip()
        ),
        "action": payload.action or "Open GreenPulse AI for precautionary guidance.",
        "recommended_action": payload.action or "Open GreenPulse AI for precautionary guidance.",
        "severity": payload.severity,
        "category": payload.category,
        "alert_type": "authorized_broadcast",
        "location_name": payload.location_name or "Monitored Region",
        "timestamp": to_iso_utc(utc_now()),
        "tag": "greenpulse-broadcast",
        "icon": "/icons/icon-any.svg",
        "badge": "/icons/badge.svg",
        "url": payload.url,
    }
    summary = dispatch_payload_to_subscriptions(db, active_subs, push_body)
    return {
        "accepted_by_push_service": summary["delivered"] > 0,
        "attempted": summary["attempted"],
        "delivered": summary["delivered"],
        "expired_cleaned": summary["expired"],
        "failed": summary["failed"],
    }
