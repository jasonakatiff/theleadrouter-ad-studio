"""Unit tests for user-scoped saved reporting views."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.deps import get_current_active_user
from app.database import get_db
from app.delivery import api as delivery_api
from app.delivery.schemas import ReportViewPayload


def test_report_view_payload_validation_and_deduplication():
    valid = ReportViewPayload(
        name="  Video   Winners  ",
        columns=["delivery", "spend", "hook_rate", "spend"],
        days=28,
        group_by="ad",
        sort_by="hook_rate",
        sort_dir="desc",
        status_filter="active",
        conversion_event="offsite_conversion.fb_pixel_lead",
        is_default=True,
    )
    assert valid.name == "Video Winners"
    assert valid.columns == ["delivery", "spend", "hook_rate"]

    with pytest.raises(ValidationError):
        ReportViewPayload(name="   ", columns=["spend"])
    with pytest.raises(ValidationError):
        ReportViewPayload(name="Bad", columns=["not_a_real_column"])
    with pytest.raises(ValidationError):
        ReportViewPayload(name="Bad", columns=["spend"], sort_by="not_real")
    with pytest.raises(ValidationError):
        ReportViewPayload(name="Bad", columns=["spend"], days=10)


def test_report_views_crud_default_switching_and_user_isolation(monkeypatch):
    store = {}
    current_user = SimpleNamespace(id="user-a", is_active=True)

    monkeypatch.setattr(
        delivery_api,
        "_load_report_views",
        lambda db, uid: [dict(v) for v in store.get(uid, [])],
    )

    def fake_save(db, uid, views):
        store[uid] = [dict(v) for v in views]

    monkeypatch.setattr(delivery_api, "_save_report_views", fake_save)

    app = FastAPI()
    app.include_router(delivery_api.router, prefix="/api/v1/delivery")
    app.dependency_overrides[get_db] = lambda: Mock()
    app.dependency_overrides[get_current_active_user] = lambda: current_user

    with TestClient(app) as client:
        # Initially empty
        r0 = client.get("/api/v1/delivery/report-views")
        assert r0.status_code == 200
        assert r0.json() == {"views": [], "default_view_id": None}

        # Create first default view
        r1 = client.post(
            "/api/v1/delivery/report-views",
            json={
                "name": "Video Scaling",
                "columns": ["delivery", "spend", "hook_rate", "hold_rate"],
                "days": 28,
                "is_default": True,
            },
        )
        assert r1.status_code == 200
        v1 = r1.json()
        assert v1["is_default"] is True

        # Create second default view -> clears default flag on first
        r2 = client.post(
            "/api/v1/delivery/report-views",
            json={
                "name": "Lead CPA Check",
                "columns": ["delivery", "results", "cost_per_result", "spend"],
                "days": 7,
                "is_default": True,
            },
        )
        assert r2.status_code == 200
        v2 = r2.json()

        listing = client.get("/api/v1/delivery/report-views").json()
        assert len(listing["views"]) == 2
        assert listing["default_view_id"] == v2["id"]
        assert listing["views"][0]["is_default"] is False
        assert listing["views"][1]["is_default"] is True

        # Update first view
        ru = client.put(
            f"/api/v1/delivery/report-views/{v1['id']}",
            json={
                "name": "Video Scaling v2",
                "columns": ["delivery", "spend", "hook_rate", "hold_rate", "cpm"],
                "days": 30,
                "is_default": False,
            },
        )
        assert ru.status_code == 200
        assert ru.json()["name"] == "Video Scaling v2"
        assert "cpm" in ru.json()["columns"]

        # Another user cannot see, update, or delete user A's views
        current_user.id = "user-b"
        assert client.get("/api/v1/delivery/report-views").json()["views"] == []
        assert client.delete(f"/api/v1/delivery/report-views/{v1['id']}").status_code == 404

        # User A deletes v1 cleanly
        current_user.id = "user-a"
        rd = client.delete(f"/api/v1/delivery/report-views/{v1['id']}")
        assert rd.status_code == 200
        assert rd.json() == {"id": v1["id"], "deleted": True}
        assert len(client.get("/api/v1/delivery/report-views").json()["views"]) == 1
