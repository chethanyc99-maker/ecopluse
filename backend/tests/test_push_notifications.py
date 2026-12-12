"""Comprehensive unit and API tests for GreenPulse Real-Time Mobile Web Push & VAPID System."""

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import SessionLocal
from app.main import app
from app.models import PushSubscription
from app.services import push_service
from app.services.alert_engine import evaluate_current_and_anomaly_alerts
from conftest import reset_test_state


def setup_module(_module) -> None:
    reset_test_state()


def _configure_test_vapid(settings) -> tuple[str, str, str, str]:
    orig = (
        settings.vapid_public_key,
        settings.vapid_private_key,
        settings.vapid_subject,
        settings.push_admin_token,
    )
    settings.vapid_public_key = "BEl62iUYgUivxIkv69yViEuiBIa-Ib9-SkvMeAtA3LFgDzkrxZJjSgSnfckjBJuBkr3qBUYIHBQFLXYp5Nksh8U"
    settings.vapid_private_key = "test-vapid-private-key-secret-never-exposed"
    settings.vapid_subject = "mailto:alerts@ecopulse.local"
    settings.push_admin_token = "test-push-admin-secret"
    return orig


def _restore_test_vapid(settings, orig: tuple[str, str, str, str]) -> None:
    settings.vapid_public_key = orig[0]
    settings.vapid_private_key = orig[1]
    settings.vapid_subject = orig[2]
    settings.push_admin_token = orig[3]


def test_push_subscribe_status_unsubscribe_and_secret_protection() -> None:
    reset_test_state()
    settings = get_settings()
    orig = _configure_test_vapid(settings)
    try:
        with TestClient(app) as client:
            # Invalid non-HTTPS endpoint rejected cleanly
            bad_ep = client.post(
                "/api/push/subscribe",
                json={
                    "endpoint": "http://evil-insecure.example.com/push/1234567890",
                    "keys": {"p256dh": "BTestPublicKeyP256DH_1234567890", "auth": "AuthSecret123"},
                },
            )
            assert bad_ep.status_code == 422

            # Subscribe Phone #1 & Phone #2
            ep1 = "https://fcm.googleapis.com/fcm/send/phone-device-one-token"
            ep2 = "https://web.push.apple.com/Qphone-device-two-token"
            sub1 = client.post(
                "/api/push/subscribe",
                json={
                    "endpoint": ep1,
                    "keys": {"p256dh": "BPhoneOnePublicKey_1234567890abcd", "auth": "PhoneOneAuthSecret"},
                    "device_label": "Android Pixel PWA",
                    "location_name": "Bengaluru",
                    "latitude": 12.9716,
                    "longitude": 77.5946,
                    "notification_radius": 15.0,
                },
            )
            assert sub1.status_code == 201
            assert sub1.json()["subscribed"] is True
            ep1_hash = sub1.json()["endpoint_hash"]

            sub2 = client.post(
                "/api/push/subscribe",
                json={
                    "endpoint": ep2,
                    "keys": {"p256dh": "BPhoneTwoPublicKey_1234567890abcd", "auth": "PhoneTwoAuthSecret"},
                    "device_label": "iPhone Safari PWA",
                    "location_name": "New Delhi",
                    "latitude": 28.6139,
                    "longitude": 77.2090,
                    "notification_radius": 15.0,
                },
            )
            assert sub2.status_code == 201

            # Status returns public VAPID key ONLY and never leaks private key, p256dh, auth, or endpoint URL
            st = client.get(f"/api/push/status?endpoint_hash={ep1_hash}")
            assert st.status_code == 200
            st_body = st.json()
            assert st_body["vapid_configured"] is True
            assert st_body["vapid_public_key"] == settings.vapid_public_key
            assert st_body["active_subscriptions"] == 2
            assert st_body["device_subscribed"] is True
            serialized_text = str(st_body)
            assert settings.vapid_private_key not in serialized_text
            assert "PhoneOneAuthSecret" not in serialized_text
            assert ep1 not in serialized_text

            # Unsubscribing device 1 keeps device 2 active
            unsub = client.post("/api/push/unsubscribe", json={"endpoint": ep1})
            assert unsub.status_code == 200
            assert unsub.json()["unsubscribed"] is True

            st_after = client.get(f"/api/push/status?endpoint_hash={ep1_hash}").json()
            assert st_after["active_subscriptions"] == 1
            assert st_after["device_subscribed"] is False
    finally:
        _restore_test_vapid(settings, orig)


def test_push_test_endpoint_protected_broadcast_and_expired_cleanup(monkeypatch) -> None:
    reset_test_state()
    settings = get_settings()
    orig = _configure_test_vapid(settings)
    sent_calls: List[Dict[str, Any]] = []

    class MockWebPushExc(Exception):
        def __init__(self, status_code: int) -> None:
            super().__init__(f"Push HTTP {status_code}")
            self.response = SimpleNamespace(status_code=status_code)

    def fake_webpush(subscription_info, data, vapid_private_key, vapid_claims, timeout=8):
        ep = subscription_info["endpoint"]
        sent_calls.append({"endpoint": ep, "data": data, "claims": vapid_claims})
        if "expired" in ep:
            raise MockWebPushExc(410)
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr(push_service, "PYWEBPUSH_AVAILABLE", True)
    monkeypatch.setattr(push_service, "webpush", fake_webpush)
    monkeypatch.setattr(push_service, "WebPushException", MockWebPushExc)

    try:
        with TestClient(app) as client:
            ep_ok = "https://fcm.googleapis.com/fcm/send/valid-phone-endpoint"
            ep_exp = "https://fcm.googleapis.com/fcm/send/expired-phone-endpoint"

            client.post(
                "/api/push/subscribe",
                json={
                    "endpoint": ep_ok,
                    "keys": {"p256dh": "BValidPhoneKey_1234567890abcdefg", "auth": "ValidAuthSecret"},
                    "location_name": "Bengaluru",
                    "latitude": 12.9716,
                    "longitude": 77.5946,
                },
            )
            client.post(
                "/api/push/subscribe",
                json={
                    "endpoint": ep_exp,
                    "keys": {"p256dh": "BExpiredPhoneKey_1234567890abcdef", "auth": "ExpiredAuthKey"},
                    "location_name": "Bengaluru",
                    "latitude": 12.9716,
                    "longitude": 77.5946,
                },
            )

            # Test push to caller's valid endpoint confirms real push acceptance
            test_ok = client.post("/api/push/test", json={"endpoint": ep_ok})
            assert test_ok.status_code == 200
            assert test_ok.json()["accepted_by_push_service"] is True
            assert test_ok.json()["delivered"] == 1
            assert "connected to your phone" in sent_calls[-1]["data"].lower()

            # Test push to expired (410) endpoint reports NOT accepted and cleans up expired subscription
            test_exp = client.post("/api/push/test", json={"endpoint": ep_exp})
            assert test_exp.status_code == 200
            assert test_exp.json()["accepted_by_push_service"] is False
            assert test_exp.json()["expired_cleaned"] == 1

            db = SessionLocal()
            try:
                exp_row = db.query(PushSubscription).filter(PushSubscription.endpoint == ep_exp).first()
                assert exp_row is not None and exp_row.is_active is False
            finally:
                db.close()

            # /api/push/send MUST enforce admin authorization
            unauth = client.post(
                "/api/push/send",
                json={"title": "Unauthorized", "message": "Should be rejected by server auth."},
            )
            assert unauth.status_code == 403

            wrong = client.post(
                "/api/push/send",
                headers={"X-Push-Admin-Token": "wrong-token"},
                json={"title": "Bad Token", "message": "Should be rejected by server auth."},
            )
            assert wrong.status_code == 403

            authorized = client.post(
                "/api/push/send",
                headers={"X-Push-Admin-Token": settings.push_admin_token},
                json={
                    "title": "GREENPULSE AI – CRITICAL NOTICE",
                    "message": "Heavy smoke verified across East Ward.",
                    "severity": "CRITICAL",
                    "location_name": "Bengaluru",
                },
            )
            assert authorized.status_code == 200
            assert authorized.json()["accepted_by_push_service"] is True
            assert authorized.json()["delivered"] == 1
    finally:
        _restore_test_vapid(settings, orig)


def test_alert_engine_push_delivery_respects_radius_and_preferences(monkeypatch) -> None:
    reset_test_state()
    settings = get_settings()
    orig = _configure_test_vapid(settings)
    dispatched: List[str] = []

    def fake_webpush(subscription_info, data, vapid_private_key, vapid_claims, timeout=8):
        dispatched.append(subscription_info["endpoint"])
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr(push_service, "PYWEBPUSH_AVAILABLE", True)
    monkeypatch.setattr(push_service, "webpush", fake_webpush)

    try:
        with TestClient(app) as client:
            ep_blr = "https://fcm.googleapis.com/fcm/send/bengaluru-subscriber"
            ep_del = "https://fcm.googleapis.com/fcm/send/delhi-far-subscriber"

            client.post(
                "/api/push/subscribe",
                json={
                    "endpoint": ep_blr,
                    "keys": {"p256dh": "BBlrPhoneKey_1234567890abcdefghi", "auth": "BlrAuthKey123"},
                    "location_name": "Bengaluru",
                    "latitude": 12.9716,
                    "longitude": 77.5946,
                    "notification_radius": 10.0,
                },
            )
            client.post(
                "/api/push/subscribe",
                json={
                    "endpoint": ep_del,
                    "keys": {"p256dh": "BDelPhoneKey_1234567890abcdefghi", "auth": "DelAuthKey123"},
                    "location_name": "New Delhi",
                    "latitude": 28.6139,
                    "longitude": 77.2090,
                    "notification_radius": 10.0,
                },
            )

        # Trigger live environmental alert in Bengaluru -> ONLY Bengaluru subscriber gets pushed
        db = SessionLocal()
        try:
            evaluate_current_and_anomaly_alerts(
                db=db,
                location_name="Bengaluru",
                latitude=12.9716,
                longitude=77.5946,
                aqi=182.0,
                pm25=98.0,
                risk_score=74.0,
                anomaly_detected=True,
                is_simulated=False,
            )
            db.commit()
        finally:
            db.close()

        assert ep_blr in dispatched
        assert ep_del not in dispatched

        # If user disables notifications in AlertPreferences, subsequent alerts must NOT trigger push
        before_count = len(dispatched)
        with TestClient(app) as client:
            client.put("/api/alert-preferences", json={"enabled": False})

        db = SessionLocal()
        try:
            evaluate_current_and_anomaly_alerts(
                db=db,
                location_name="Bengaluru",
                latitude=12.9716,
                longitude=77.5946,
                temperature_c=42.5,
                apparent_temp_c=44.0,
                risk_score=84.0,
                is_simulated=False,
            )
            db.commit()
        finally:
            db.close()
        assert len(dispatched) == before_count
    finally:
        _restore_test_vapid(settings, orig)
