"""Telemetry slice front-door contract and real PostgreSQL persistence tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.core.security import create_access_token, get_password_hash
from app.database import Base, get_db
from app.slices.platform import Role, User
from app.slices.telemetry import (
    ClientBatch,
    ClientEvent,
    FeedbackCreate,
    FeedbackSubmission,
    TelemetryEvent,
    TelemetryRoute,
    event_data,
    limit_rate,
    reset_rate_limits,
    router,
    safe_page,
    telemetry_router,
    time_window,
)


def _isolated_engine():
    url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    parsed = urlsplit(url)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or not parsed.path.startswith("/test_"):
        raise RuntimeError("Telemetry slice tests require an isolated localhost test_* PostgreSQL database")
    return create_engine(url, pool_size=1, max_overflow=0)


def test_telemetry_front_door_exports_router_and_forwarding_shim():
    from app.api.v1 import telemetry as telemetry_shim

    assert isinstance(router, APIRouter)
    assert router is telemetry_router
    assert telemetry_shim.router is router
    assert telemetry_shim.TelemetryRoute is TelemetryRoute
    assert telemetry_shim.ClientBatch is ClientBatch
    assert telemetry_shim.ClientEvent is ClientEvent
    assert telemetry_shim.FeedbackCreate is FeedbackCreate

    paths = {route.path for route in router.routes}
    assert {
        "/capabilities",
        "/events",
        "/traces/{trace_id}",
        "/errors",
        "/metrics",
        "/health",
        "/client-events",
        "/feedback",
    } <= paths


def test_telemetry_service_helpers_sanitize_urls_and_validate_windows():
    assert (
        safe_page("https://example.com/settings/api-keys?access_token=secret#frag")
        == "/settings/api-keys"
    )

    with pytest.raises(HTTPException) as naive_exc:
        time_window(datetime(2026, 9, 1, 12, 0, 0), None)
    assert naive_exc.value.status_code == 422
    assert naive_exc.value.detail["error"]["code"] == "TIMEZONE_REQUIRED"

    now = datetime.now(timezone.utc)
    with pytest.raises(HTTPException) as wide_exc:
        time_window(now - timedelta(days=365), now)
    assert wide_exc.value.status_code == 422
    assert wide_exc.value.detail["error"]["code"] == "INVALID_TIME_RANGE"

    reset_rate_limits()
    limit_rate(("test-slice-rate", "user-1"), 2, cost=2)
    with pytest.raises(HTTPException) as rate_exc:
        limit_rate(("test-slice-rate", "user-1"), 2, cost=1)
    assert rate_exc.value.status_code == 429
    reset_rate_limits()


def test_telemetry_slice_router_persists_feedback_and_serves_diagnostics():
    engine = _isolated_engine()
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine)

    user_id = str(uuid4())
    created_event_id = None

    with session_factory() as db:
        admin_role = db.query(Role).filter(Role.name == "admin").first()
        if admin_role is None:
            admin_role = Role(name="admin", description="Administrator")
            db.add(admin_role)
            db.flush()

        admin_user = User(
            id=user_id,
            email=f"test-telemetry-slice-{uuid4()}@example.com",
            hashed_password=get_password_hash("test-telemetry-password"),
            name="test-telemetry-admin",
            is_active=True,
        )
        admin_user.roles.append(admin_role)
        db.add(admin_user)
        db.commit()

        app = FastAPI()
        app.include_router(telemetry_router, prefix="/api/v1/telemetry")
        app.dependency_overrides[get_db] = lambda: db

        headers = {"Authorization": f"Bearer {create_access_token({'sub': user_id})}"}
        try:
            with TestClient(app) as client:
                fb_resp = client.post(
                    "/api/v1/telemetry/feedback",
                    headers=headers,
                    json={
                        "message": "test-slice-feedback durable storage check",
                        "category": "idea",
                        "page": "/telemetry?token=secret-value",
                    },
                )
                assert fb_resp.status_code == 201, fb_resp.text
                created_event_id = fb_resp.json()["id"]

                event_row = db.get(TelemetryEvent, created_event_id)
                assert event_row is not None
                serialized = event_data(event_row)
                assert serialized["kind"] == "feedback"
                assert "secret-value" not in str(serialized["attributes"])

                sub_row = (
                    db.query(FeedbackSubmission)
                    .filter(FeedbackSubmission.event_id == created_event_id)
                    .one()
                )
                assert sub_row.category == "idea"
                assert sub_row.page == "/telemetry"

                health_resp = client.get("/api/v1/telemetry/health", headers=headers)
                assert health_resp.status_code == 200
                assert health_resp.json()["database"] == "reachable"
        finally:
            if created_event_id is not None:
                db.query(FeedbackSubmission).filter(
                    FeedbackSubmission.event_id == created_event_id
                ).delete()
                db.query(TelemetryEvent).filter(
                    TelemetryEvent.id == created_event_id
                ).delete()
            user_row = db.get(User, user_id)
            if user_row is not None:
                db.delete(user_row)
            db.commit()
    engine.dispose()
