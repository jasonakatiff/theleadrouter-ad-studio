"""Unit tests for the Agent Automation API handoff deliverables (Meta/Google/TikTok controls, adoption, custom tags, filters)."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.analytics.models import AnalyticsAudit
from app.analytics.patterns import analyze_patterns, features
from app.core.deps import get_current_active_user, require_permission
from app.creatives import api as creatives_api
from app.creatives.models import CreativeAsset
from app.creatives.schemas import MetadataEdit, validate_custom_tags
from app.creatives.service import snapshot as creative_snapshot
from app.database import get_db
from app.delivery import api as delivery_api
from app.delivery.models import DeliveryMutation, DeliverySync, ManagedAd
from app.api.v1 import google_ads as google_ads_api
from app.api.v1 import tiktok_ads as tiktok_ads_api


class FakeDB:
    """Minimal in-memory SQLAlchemy Session double for fast isolated unit tests."""

    def __init__(self):
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))
        self.mutations = []
        self.managed_ads = []
        self.syncs = []
        self.audits = []
        self.events = []
        self.assets = {}
        self.meta_connections = []
        self.google_connections = []
        self.tiktok_connections = []
        self.committed = 0

    def add(self, obj):
        if isinstance(obj, DeliveryMutation):
            if not obj.id:
                obj.id = f"mut-{len(self.mutations) + 1}"
            self.mutations.append(obj)
        elif isinstance(obj, ManagedAd):
            if not obj.id:
                obj.id = f"mad-{len(self.managed_ads) + 1}"
            if not obj.created_at:
                obj.created_at = datetime.now(timezone.utc)
            self.managed_ads.append(obj)
        elif isinstance(obj, DeliverySync):
            self.syncs.append(obj)
        elif isinstance(obj, AnalyticsAudit):
            self.audits.append(obj)
        elif isinstance(obj, CreativeAsset):
            if not obj.id:
                obj.id = f"asset-{len(self.assets) + 1}"
            if not obj.created_at:
                obj.created_at = datetime.now(timezone.utc)
            self.assets[obj.id] = obj
        else:
            self.events.append(obj)

    def flush(self):
        pass

    def rollback(self):
        pass

    def expunge(self, obj):
        if isinstance(obj, DeliveryMutation) and obj in self.mutations:
            self.mutations.remove(obj)

    def commit(self):
        self.committed += 1

    def get(self, model, identity, **kwargs):
        if model is CreativeAsset:
            return self.assets.get(identity)
        if model is DeliveryMutation:
            return next((m for m in self.mutations if m.id == identity), None)
        return None

    def execute(self, stmt, params=None):
        sql = str(stmt)
        if "INSERT INTO delivery_syncs" in sql:
            # pg_insert into delivery_syncs
            compiled = stmt.compile()
            vals = compiled.params
            key = (vals.get("owner_id"), vals.get("account_id"), vals.get("kind"))
            if not any((s.owner_id, s.account_id, s.kind) == key for s in self.syncs):
                self.syncs.append(
                    DeliverySync(
                        id=f"sync-{len(self.syncs) + 1}",
                        owner_id=vals["owner_id"],
                        account_id=vals["account_id"],
                        kind=vals["kind"],
                        status="idle",
                        failures=0,
                        next_run_at=vals.get("next_run_at") or datetime.now(timezone.utc),
                    )
                )
        return Mock()

    def scalar(self, stmt):
        sql = str(stmt)
        compiled = stmt.compile()
        params = compiled.params
        if "FROM delivery_mutations" in sql:
            owner_id = params.get("owner_id_1")
            req_key = params.get("request_key_1")
            for m in self.mutations:
                if m.owner_id == owner_id and m.request_key == req_key:
                    return m
            return None
        if "FROM managed_ads" in sql:
            if "managed_ads.id =" in sql:
                mid = params.get("id_1")
                return next((a for a in self.managed_ads if a.id == mid), None)
            acc = params.get("account_id_1")
            fb_id = params.get("fb_ad_id_1")
            return next(
                (a for a in self.managed_ads if a.account_id == acc and a.fb_ad_id == fb_id),
                None,
            )
        if "FROM delivery_syncs" in sql:
            owner = params.get("owner_id_1")
            acc = params.get("account_id_1")
            kind = params.get("kind_1")
            return next(
                (
                    s
                    for s in self.syncs
                    if s.owner_id == owner and s.account_id == acc and s.kind == kind
                ),
                None,
            )
        if "FROM creative_assets" in sql:
            aid = params.get("id_1")
            return self.assets.get(aid)
        return None

    def scalars(self, stmt):
        sql = str(stmt)
        if "FROM meta_ads_connections" in sql:
            return SimpleNamespace(all=lambda: list(self.meta_connections))
        return SimpleNamespace(all=lambda: [])

    def query(self, model):
        if model.__name__ == "GoogleAdsConnection":
            rows = list(self.google_connections)
        elif model.__name__ == "TikTokAdsConnection":
            rows = list(self.tiktok_connections)
        else:
            rows = []

        class _Q:
            def __init__(self, items):
                self._items = items

            def filter(self, *conds):
                out = list(self._items)
                for cond in conds:
                    left = getattr(cond, "left", None)
                    right = getattr(cond, "right", None)
                    col = getattr(left, "name", None)
                    val = getattr(right, "value", None)
                    if col and val is not None:
                        if col == "workspace_id":
                            out = [r for r in out if getattr(r, "workspace_id", "default") == val]
                        else:
                            out = [r for r in out if getattr(r, col, None) == val]
                    elif col == "is_active":
                        out = [r for r in out if getattr(r, "is_active", False) is True]
                return _Q(out)

            def first(self):
                return self._items[0] if self._items else None

        return _Q(rows)


def _make_user(user_id="user-1", admin=False):
    return SimpleNamespace(
        id=user_id,
        name="Agent User",
        is_active=True,
        has_role=lambda role: admin and role == "admin",
        has_permission=lambda perm: True,
    )


def _delivery_client(db, user):
    app = FastAPI()
    app.include_router(delivery_api.router, prefix="/api/v1/delivery")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_active_user] = lambda: user
    app.dependency_overrides[require_permission("campaigns:write")] = lambda: user
    # Also override any closure generated by require_permission via dependency matching
    for route in app.routes:
        dependant = getattr(route, "dependant", None)
        if not dependant:
            continue
        for dep in dependant.dependencies:
            if dep.call.__name__ == "permission_checker":
                app.dependency_overrides[dep.call] = lambda: user
    return TestClient(app)


def test_meta_status_mutation_idempotency_conflict_and_managed_ad_update(monkeypatch):
    db = FakeDB()
    user = _make_user()
    managed = ManagedAd(
        id="mad-1",
        job_id="job-1",
        source_kind="delivery_queue",
        owner_id=user.id,
        account_id="act_1984304298817094",
        fb_ad_id="1234567890",
        fb_adset_id="999",
        fb_creative_id="888",
        name="Canary Ad",
        effective_status="ACTIVE",
        binding_revision=0,
    )
    db.managed_ads.append(managed)

    provider = Mock()
    provider.ad_account_id = "act_1984304298817094"
    provider.get_meta_object.side_effect = [
        {
            "id": "1234567890",
            "account_id": "1984304298817094",
            "status": "ACTIVE",
            "effective_status": "ACTIVE",
            "adset_id": "999",
            "creative": {"id": "888"},
            "metadata": {"type": "ad"},
        },
        {
            "id": "1234567890",
            "status": "PAUSED",
            "effective_status": "PAUSED",
        },
    ]
    provider.update_meta_object.return_value = {"success": True}
    monkeypatch.setattr(delivery_api.DeliveryProvider, "for_user", classmethod(lambda cls, d, u: provider))

    client = _delivery_client(db, user)
    payload = {
        "account_id": "act_1984304298817094",
        "status": "PAUSED",
        "request_key": "agent-kill-20261214-ad123-paused",
        "reason": "Wilson LB CTR below floor after 1200 impressions",
    }
    r1 = client.post("/api/v1/delivery/meta/ads/1234567890/status", json=payload)
    assert r1.status_code == 200
    body = r1.json()
    assert body["object_type"] == "ad"
    assert body["previous_status"] == "ACTIVE"
    assert body["status"] == "PAUSED"
    assert body["effective_status"] == "PAUSED"
    assert body["replayed"] is False
    assert managed.effective_status == "PAUSED"
    assert managed.status_synced_at is not None
    assert len(db.mutations) == 1
    assert provider.update_meta_object.call_count == 1

    # Identical replay returns replayed=True and makes 0 extra provider calls
    r2 = client.post("/api/v1/delivery/meta/ads/1234567890/status", json=payload)
    assert r2.status_code == 200
    assert r2.json()["replayed"] is True
    assert provider.update_meta_object.call_count == 1

    # Same request_key with changed payload (status OR reason) -> 409 SUBMISSION_CONFLICT
    conflict = client.post(
        "/api/v1/delivery/meta/ads/1234567890/status",
        json={**payload, "status": "ACTIVE"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "SUBMISSION_CONFLICT"

    conflict_reason = client.post(
        "/api/v1/delivery/meta/ads/1234567890/status",
        json={**payload, "reason": "Different audit reason"},
    )
    assert conflict_reason.status_code == 409
    assert conflict_reason.json()["error"]["code"] == "SUBMISSION_CONFLICT"

    # Unauthorized account_id -> 404 NOT_FOUND
    unauth = client.post(
        "/api/v1/delivery/meta/ads/1234567890/status",
        json={**payload, "account_id": "act_999999999", "request_key": "other-key"},
    )
    assert unauth.status_code == 404
    assert unauth.json()["error"]["code"] == "NOT_FOUND"


def test_meta_budget_guardrails_minimum_and_large_delta(monkeypatch):
    db = FakeDB()
    user = _make_user()

    provider = Mock()
    provider.ad_account_id = "act_1984304298817094"
    provider.get_meta_object.return_value = {
        "id": "555555",
        "account_id": "1984304298817094",
        "daily_budget": "5000",
        "optimization_goal": "OFFSITE_CONVERSIONS",
        "metadata": {"type": "adset"},
    }
    provider.account_budget_info.return_value = {
        "id": "act_1984304298817094",
        "currency": "USD",
        "min_daily_budget": 1000,
    }
    provider.update_meta_object.return_value = {"success": True}
    monkeypatch.setattr(delivery_api.DeliveryProvider, "for_user", classmethod(lambda cls, d, u: provider))

    client = _delivery_client(db, user)

    # Below minimum -> 422 BUDGET_BELOW_MINIMUM
    r_min = client.patch(
        "/api/v1/delivery/meta/adsets/555555/budget",
        json={
            "account_id": "act_1984304298817094",
            "daily_budget_minor": 500,
            "request_key": "budget-below-min",
            "reason": "Test minimum",
        },
    )
    assert r_min.status_code == 422
    assert r_min.json()["error"]["code"] == "BUDGET_BELOW_MINIMUM"
    assert provider.update_meta_object.call_count == 0

    # > 50% increase without confirm_large_delta -> 422 BUDGET_DELTA_EXCEEDS_GUARDRAIL
    r_guard = client.patch(
        "/api/v1/delivery/meta/adsets/555555/budget",
        json={
            "account_id": "act_1984304298817094",
            "daily_budget_minor": 8000,
            "request_key": "budget-large-blocked",
            "reason": "Scale 60%",
            "confirm_large_delta": False,
        },
    )
    assert r_guard.status_code == 422
    assert r_guard.json()["error"]["code"] == "BUDGET_DELTA_EXCEEDS_GUARDRAIL"
    assert provider.update_meta_object.call_count == 0

    # > 50% increase WITH confirm_large_delta=True succeeds and audits
    r_ok = client.patch(
        "/api/v1/delivery/meta/adsets/555555/budget",
        json={
            "account_id": "act_1984304298817094",
            "daily_budget_minor": 8000,
            "request_key": "budget-large-confirmed",
            "reason": "Explicit scale 60%",
            "confirm_large_delta": True,
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["previous_budget_minor"] == 5000
    assert r_ok.json()["daily_budget_minor"] == 8000
    assert db.mutations[-1].previous_budget_minor == 5000
    assert db.mutations[-1].new_budget_minor == 8000


def test_adopt_external_meta_ad_and_creative_binding_optimistic_lock(monkeypatch):
    db = FakeDB()
    user = _make_user()
    asset1 = CreativeAsset(
        id="550e8400-e29b-41d4-a716-446655440000",
        source_type="external_upload",
        created_by_id=user.id,
        name="Hook A",
        media_url="https://cdn.example.com/a.mp4",
        media_type="video",
        analysis_status="ready",
        metadata_values={"visual_style": "ugc"},
        custom_tags={"angle_id": "speed_to_lead", "lr_ad_id": "lr_001"},
        metadata_revision=1,
    )
    asset2 = CreativeAsset(
        id="550e8400-e29b-41d4-a716-446655440001",
        source_type="external_upload",
        created_by_id=user.id,
        name="Hook B",
        media_url="https://cdn.example.com/b.mp4",
        media_type="video",
        analysis_status="ready",
        metadata_values={"visual_style": "founder"},
        custom_tags={"angle_id": "ping_post_margin"},
        metadata_revision=1,
    )
    db.add(asset1)
    db.add(asset2)

    provider = Mock()
    provider.ad_account_id = "act_1984304298817094"
    provider.ad_status.return_value = {
        "id": "120214567890123",
        "name": "External Winner Ad",
        "account_id": "1984304298817094",
        "adset_id": "120214567890000",
        "effective_status": "ACTIVE",
        "creative": {"id": "120214567890999"},
    }
    monkeypatch.setattr(delivery_api.DeliveryProvider, "for_user", classmethod(lambda cls, d, u: provider))
    monkeypatch.setattr("app.creatives.service.lock_asset", lambda d, i: None)

    client = _delivery_client(db, user)

    r1 = client.post(
        "/api/v1/delivery/managed-ads/adopt",
        json={
            "account_id": "act_1984304298817094",
            "fb_ad_id": "120214567890123",
            "creative_asset_id": asset1.id,
        },
    )
    assert r1.status_code == 200
    adopted = r1.json()
    assert adopted["adopted"] is True
    assert adopted["job_id"] is None
    assert adopted["source_kind"] == "external_adopted"
    assert adopted["binding_revision"] == 1
    assert adopted["creative_snapshot"]["custom_tags"]["angle_id"] == "speed_to_lead"
    assert any(s.kind == "performance" for s in db.syncs)
    assert any(a.action == "meta_ad_adopted" for a in db.audits)

    # Re-adopting existing queue-launched ad is a safe no-op without overwriting snapshot
    queued_ad = ManagedAd(
        id="mad-queued",
        job_id="job-queued-1",
        source_kind="delivery_queue",
        owner_id=user.id,
        account_id="act_1984304298817094",
        fb_ad_id="120214567890555",
        fb_adset_id="120214567890000",
        fb_creative_id="120214567890888",
        name="Queued Ad",
        creative_asset_id=asset1.id,
        creative_snapshot={"asset_id": asset1.id, "marker": "original"},
        binding_revision=0,
    )
    db.add(queued_ad)
    provider.ad_status.return_value = {
        "id": "120214567890555",
        "name": "Queued Ad",
        "account_id": "1984304298817094",
        "adset_id": "120214567890000",
        "effective_status": "ACTIVE",
        "creative": {"id": "120214567890888"},
    }
    r_noop = client.post(
        "/api/v1/delivery/managed-ads/adopt",
        json={
            "account_id": "act_1984304298817094",
            "fb_ad_id": "120214567890555",
            "creative_asset_id": asset2.id,
        },
    )
    assert r_noop.status_code == 200
    assert r_noop.json()["adopted"] is False
    assert queued_ad.creative_snapshot == {"asset_id": asset1.id, "marker": "original"}

    # PUT /managed-ads/{id}/creative enforces expected_revision
    r_stale = client.put(
        f"/api/v1/delivery/managed-ads/{adopted['id']}/creative",
        json={"creative_asset_id": asset2.id, "expected_revision": 0},
    )
    assert r_stale.status_code == 409
    assert r_stale.json()["error"]["code"] == "REVISION_CONFLICT"

    r_link = client.put(
        f"/api/v1/delivery/managed-ads/{adopted['id']}/creative",
        json={"creative_asset_id": asset2.id, "expected_revision": 1},
    )
    assert r_link.status_code == 200
    assert r_link.json()["binding_revision"] == 2
    assert r_link.json()["creative_asset_id"] == asset2.id
    link_audit = [a for a in db.audits if a.action == "creative_linked"][-1]
    assert link_audit.details["before"]["asset_id"] == asset1.id
    assert link_audit.details["after"]["asset_id"] == asset2.id


def test_custom_tags_validation_snapshot_immutability_and_pattern_features():
    valid = validate_custom_tags(
        {
            "brand_slug": "leadrouter",
            "offer_slug": "book_a_demo",
            "angle_id": "  ping_post_margin  ",
            "lr_ad_id": "lr_20261214_a01",
        }
    )
    assert valid["angle_id"] == "ping_post_margin"

    # Rejects > 32 keys, uppercase/spaces, non-string values, empty strings
    with pytest.raises(ValueError):
        validate_custom_tags({f"k_{i}": "v" for i in range(33)})
    with pytest.raises(ValueError):
        validate_custom_tags({"BadKey": "v"})
    with pytest.raises(ValueError):
        validate_custom_tags({"bad key": "v"})
    with pytest.raises(ValueError):
        validate_custom_tags({"nested": {"a": "b"}})
    with pytest.raises(ValueError):
        validate_custom_tags({"num": 123})
    with pytest.raises(ValueError):
        validate_custom_tags({"blank": "   "})

    # MetadataEdit accepts custom_tags/name without requiring metadata, rejects empty edit
    edit_tags = MetadataEdit(expected_revision=1, custom_tags={"hook_id": "h01"})
    assert edit_tags.custom_tags == {"hook_id": "h01"}
    with pytest.raises(ValidationError):
        MetadataEdit(expected_revision=1)

    # Snapshot freezes custom_tags independently of subsequent asset edits
    asset = CreativeAsset(
        id="asset-tag-1",
        source_type="external_upload",
        created_by_id="u1",
        name="Test",
        media_url="https://cdn.example.com/x.png",
        media_type="image",
        metadata_values={"visual_style": "ugc"},
        custom_tags={"angle_id": "speed_to_lead", "hook_id": "h01"},
        metadata_revision=1,
    )
    snap = creative_snapshot(asset)
    asset.custom_tags["angle_id"] = "mutated_later"
    assert snap["custom_tags"]["angle_id"] == "speed_to_lead"

    # features(snapshot) emits ("tag:<key>", "<normalized_value>")
    feats = features(snap)
    assert ("tag:angle_id", "speed_to_lead") in feats
    assert ("tag:hook_id", "h01") in feats

    # Pattern analysis runs cleanly with custom tags
    rows = []
    for idx in range(6):
        rows.append(
            {
                "ad_key": f"ad-{idx}",
                "platform": "meta",
                "account_id": "act_1",
                "group_id": "adset_1",
                "external_ad_id": str(100 + idx),
                "report_date": "2026-12-01",
                "attribution": "7d_click",
                "currency": "USD",
                "timezone": "UTC",
                "objective": "leads",
                "format": "video",
                "impressions": 2000,
                "clicks": 80 if idx < 3 else 20,
                "outbound_clicks": 60 if idx < 3 else 15,
                "spend": "100.00",
                "conversions": 10 if idx < 3 else 2,
                "conversion_value": None,
                "video_3s_views": 900,
                "thruplays": 300,
                "engagements": 100,
                "snapshot": {
                    "asset_id": f"a-{idx}",
                    "metadata": {"visual_style": "ugc" if idx < 3 else "static"},
                    "custom_tags": {"angle_id": "speed_to_lead" if idx < 3 else "generic"},
                },
            }
        )
    from app.analytics.schemas import PatternConfig

    options = PatternConfig(
        metric="outbound_ctr",
        days=28,
        maturity_days=2,
        min_cohort_creatives=4,
        min_impressions=1000,
        min_cohort_conversions=1,
        min_trait_creatives=3,
        winner_percent=50,
        max_fdr=0.10,
    )
    result = analyze_patterns(rows, options, now=datetime(2026, 12, 10, tzinfo=timezone.utc))
    assert result["coverage"]["eligible_creatives"] == 6
    assert result["tested_patterns"] > 0
    assert any(
        any(t["field"] == "tag:angle_id" and t["value"] == "speed_to_lead" for t in p["traits"])
        for p in result["data"]
    )


def test_creatives_upload_and_tag_filter_validation(monkeypatch):
    db = FakeDB()
    user = _make_user()
    app = FastAPI()
    app.include_router(creatives_api.router, prefix="/api/v1/creatives")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_active_user] = lambda: user
    for route in app.routes:
        dependant = getattr(route, "dependant", None)
        if dependant:
            for dep in dependant.dependencies:
                if dep.call.__name__ == "permission_checker":
                    app.dependency_overrides[dep.call] = lambda: user
    client = TestClient(app)

    # Supplying only tag_key without tag_value -> 422
    r_half = client.get("/api/v1/creatives?tag_key=lr_ad_id")
    assert r_half.status_code == 422
    assert r_half.json()["error"]["code"] == "VALIDATION_ERROR"

    # Upload with custom_tags_json and custom name
    monkeypatch.setattr(creatives_api, "store_upload", lambda f: "https://cdn.example.com/u.png")
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    r_up = client.post(
        "/api/v1/creatives/uploads",
        files={"file": ("raw.png", png_bytes, "image/png")},
        data={
            "name": "Agent Hook 01",
            "custom_tags_json": '{"lr_ad_id": "lr_20261214_a01", "angle_id": "speed"}',
        },
    )
    assert r_up.status_code == 201
    uploaded = r_up.json()
    assert uploaded["name"] == "Agent Hook 01"
    assert uploaded["custom_tags"] == {"lr_ad_id": "lr_20261214_a01", "angle_id": "speed"}

    # Invalid custom_tags_json -> 422
    r_bad = client.post(
        "/api/v1/creatives/uploads",
        files={"file": ("raw.png", png_bytes, "image/png")},
        data={"custom_tags_json": '{"Bad Key": "x"}'},
    )
    assert r_bad.status_code == 422
    assert r_bad.json()["error"]["code"] == "VALIDATION_ERROR"


def test_google_and_tiktok_parity_budget_and_status_guardrails(monkeypatch):
    db = FakeDB()
    user = _make_user()
    db.google_connections.append(
        SimpleNamespace(
            user_id=user.id,
            customer_id="1234567890",
            encrypted_refresh_token="enc",
            is_active=True,
        )
    )
    db.tiktok_connections.append(
        SimpleNamespace(
            user_id=user.id,
            advertiser_id="777888999",
            encrypted_refresh_token="enc",
            encrypted_access_token="enc",
            is_active=True,
        )
    )

    monkeypatch.setattr(google_ads_api, "decrypt_token", lambda x: "plain-refresh")
    monkeypatch.setattr(google_ads_api, "get_valid_access_token", AsyncMock(return_value="tok"))
    monkeypatch.setattr(
        google_ads_api,
        "get_google_campaign_budget",
        AsyncMock(
            return_value={
                "campaign_id": "42",
                "budget_resource_name": "customers/1234567890/campaignBudgets/9",
                "daily_budget_micros": 50_000_000,
                "explicitly_shared": False,
                "period": "DAILY",
                "total_amount_micros": 0,
            }
        ),
    )
    g_update = AsyncMock(return_value={"daily_budget_micros": 60_000_000})
    monkeypatch.setattr(google_ads_api, "update_google_campaign_budget", g_update)
    monkeypatch.setattr(type(google_ads_api.settings), "google_ads_enabled", property(lambda self: True))

    monkeypatch.setattr(tiktok_ads_api, "get_valid_access_token", AsyncMock(return_value="tt-tok"))
    monkeypatch.setattr(
        tiktok_ads_api,
        "get_campaign_info",
        AsyncMock(
            return_value={
                "campaign_id": "99",
                "operation_status": "ENABLE",
                "budget_mode": "BUDGET_MODE_DAY",
                "currency": "USD",
                "minor_exponent": 2,
                "daily_budget_minor": 5000,
            }
        ),
    )
    tt_status = AsyncMock(return_value={"campaign_ids": ["99"]})
    tt_budget = AsyncMock(return_value={"campaign_id": "99"})
    monkeypatch.setattr(tiktok_ads_api, "update_tiktok_campaign_status", tt_status)
    monkeypatch.setattr(tiktok_ads_api, "update_tiktok_campaign_budget", tt_budget)
    monkeypatch.setattr(type(tiktok_ads_api.settings), "tiktok_ads_enabled", property(lambda self: True))

    app = FastAPI()
    app.include_router(google_ads_api.router, prefix="/api/v1/google-ads")
    app.include_router(tiktok_ads_api.router, prefix="/api/v1/tiktok-ads")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_active_user] = lambda: user
    for route in app.routes:
        dependant = getattr(route, "dependant", None)
        if dependant:
            for dep in dependant.dependencies:
                if dep.call.__name__ == "permission_checker":
                    app.dependency_overrides[dep.call] = lambda: user
    client = TestClient(app)

    # Google budget > 50% blocked with DeliveryRoute error envelope
    rg_block = client.patch(
        "/api/v1/google-ads/campaigns/42/budget",
        json={
            "customer_id": "123-456-7890",
            "daily_budget_micros": 90_000_000,
            "request_key": "g-scale-blocked",
            "reason": "Too large",
        },
    )
    assert rg_block.status_code == 422
    assert rg_block.json()["error"]["code"] == "BUDGET_DELTA_EXCEEDS_GUARDRAIL"

    # Google budget 20% step succeeds & replays idempotently
    g_body = {
        "customer_id": "123-456-7890",
        "daily_budget_micros": 60_000_000,
        "request_key": "g-scale-20",
        "reason": "20% step",
    }
    rg1 = client.patch("/api/v1/google-ads/campaigns/42/budget", json=g_body)
    assert rg1.status_code == 200
    assert rg1.json()["replayed"] is False
    rg2 = client.patch("/api/v1/google-ads/campaigns/42/budget", json=g_body)
    assert rg2.status_code == 200
    assert rg2.json()["replayed"] is True
    assert g_update.call_count == 1

    # TikTok pause + budget guardrail
    rt_pause = client.post(
        "/api/v1/tiktok-ads/campaigns/99/pause",
        json={"request_key": "tt-pause-1", "reason": "CPA spike"},
    )
    assert rt_pause.status_code == 200
    assert rt_pause.json()["status"] == "PAUSED"
    assert tt_status.call_count == 1

    rt_block = client.patch(
        "/api/v1/tiktok-ads/campaigns/99/budget",
        json={
            "daily_budget_minor": 9000,
            "request_key": "tt-scale-block",
            "reason": "Too big",
        },
    )
    assert rt_block.status_code == 422
    assert rt_block.json()["error"]["code"] == "BUDGET_DELTA_EXCEEDS_GUARDRAIL"

    rt_ok = client.patch(
        "/api/v1/tiktok-ads/campaigns/99/budget",
        json={
            "daily_budget_minor": 6000,
            "request_key": "tt-scale-ok",
            "reason": "20% scale",
        },
    )
    assert rt_ok.status_code == 200
    assert rt_ok.json()["daily_budget_minor"] == 6000
    assert tt_budget.call_count == 1

    # TikTok enable endpoint parity
    rt_enable = client.post(
        "/api/v1/tiktok-ads/campaigns/99/enable",
        json={"request_key": "tt-enable-1", "reason": "Resume winner"},
    )
    assert rt_enable.status_code == 200
    assert rt_enable.json()["status"] == "ACTIVE"
    assert rt_enable.json()["operation_status"] == "ENABLE"


def test_meta_object_type_verification_blocks_wrong_type_ids_on_all_five_routes(monkeypatch):
    from app.delivery.provider import ProviderError

    db = FakeDB()
    user = _make_user()
    provider = Mock()
    provider.ad_account_id = "act_1984304298817094"
    provider.account_budget_info.return_value = {"id": "act_1984304298817094", "min_daily_budget": 1000}
    provider.update_meta_object.return_value = {"success": True}
    monkeypatch.setattr(delivery_api.DeliveryProvider, "for_user", classmethod(lambda cls, d, u: provider))
    client = _delivery_client(db, user)

    # 1. Campaign ID sent to /meta/ads/{id}/status -> 404 NOT_FOUND, 0 writes
    provider.get_meta_object.return_value = {
        "id": "9001",
        "account_id": "1984304298817094",
        "status": "ACTIVE",
        "effective_status": "ACTIVE",
        "objective": "OUTCOME_LEADS",
        "metadata": {"type": "campaign"},
    }
    r1 = client.post(
        "/api/v1/delivery/meta/ads/9001/status",
        json={"account_id": "act_1984304298817094", "status": "PAUSED", "request_key": "t1", "reason": "kill ad"},
    )
    assert r1.status_code == 404
    assert r1.json()["error"]["code"] == "NOT_FOUND"

    # 2. Campaign ID sent to /meta/adsets/{id}/status -> 404
    r2 = client.post(
        "/api/v1/delivery/meta/adsets/9001/status",
        json={"account_id": "act_1984304298817094", "status": "PAUSED", "request_key": "t2", "reason": "kill adset"},
    )
    assert r2.status_code == 404

    # 3. Ad ID sent to /meta/campaigns/{id}/status -> 404
    provider.get_meta_object.return_value = {
        "id": "9002",
        "account_id": "1984304298817094",
        "status": "ACTIVE",
        "effective_status": "ACTIVE",
        "adset_id": "111",
        "metadata": {"type": "ad"},
    }
    r3 = client.post(
        "/api/v1/delivery/meta/campaigns/9002/status",
        json={"account_id": "act_1984304298817094", "status": "PAUSED", "request_key": "t3", "reason": "kill camp"},
    )
    assert r3.status_code == 404

    # 4. Campaign ID sent to /meta/adsets/{id}/budget -> 404
    provider.get_meta_object.return_value = {
        "id": "9001",
        "account_id": "1984304298817094",
        "daily_budget": "5000",
        "objective": "OUTCOME_LEADS",
        "metadata": {"type": "campaign"},
    }
    r4 = client.patch(
        "/api/v1/delivery/meta/adsets/9001/budget",
        json={"account_id": "act_1984304298817094", "daily_budget_minor": 6000, "request_key": "t4", "reason": "scale"},
    )
    assert r4.status_code == 404

    # 5. Graph error code 100 (nonexisting field on wrong node type) on /meta/campaigns/{id}/budget -> 404
    provider.get_meta_object.side_effect = ProviderError("Facebook denied the request", permanent=True, error_code=100)
    r5 = client.patch(
        "/api/v1/delivery/meta/campaigns/9003/budget",
        json={"account_id": "act_1984304298817094", "daily_budget_minor": 6000, "request_key": "t5", "reason": "scale"},
    )
    assert r5.status_code == 404
    assert provider.update_meta_object.call_count == 0


def test_meta_post_write_effective_status_and_uncertain_write_protection(monkeypatch):
    from app.delivery.provider import ProviderError

    db = FakeDB()
    user = _make_user()
    managed = ManagedAd(
        id="mad-parent-paused",
        job_id="job-pp",
        source_kind="delivery_queue",
        owner_id=user.id,
        account_id="act_1984304298817094",
        fb_ad_id="1234567890",
        fb_adset_id="999",
        fb_creative_id="888",
        name="Parent Paused Ad",
        effective_status="CAMPAIGN_PAUSED",
        binding_revision=0,
    )
    db.managed_ads.append(managed)

    provider = Mock()
    provider.ad_account_id = "act_1984304298817094"
    # Activating ad whose parent campaign is paused observes CAMPAIGN_PAUSED
    provider.get_meta_object.side_effect = [
        {
            "id": "1234567890",
            "account_id": "1984304298817094",
            "status": "PAUSED",
            "effective_status": "CAMPAIGN_PAUSED",
            "adset_id": "999",
            "creative": {"id": "888"},
            "metadata": {"type": "ad"},
        },
        {
            "id": "1234567890",
            "status": "ACTIVE",
            "effective_status": "CAMPAIGN_PAUSED",
        },
    ]
    provider.update_meta_object.return_value = {"success": True}
    monkeypatch.setattr(delivery_api.DeliveryProvider, "for_user", classmethod(lambda cls, d, u: provider))
    client = _delivery_client(db, user)

    r_act = client.post(
        "/api/v1/delivery/meta/ads/1234567890/status",
        json={"account_id": "act_1984304298817094", "status": "ACTIVE", "request_key": "act-parent-paused", "reason": "resume"},
    )
    assert r_act.status_code == 200
    assert r_act.json()["previous_status"] == "PAUSED"
    assert r_act.json()["status"] == "ACTIVE"
    assert r_act.json()["effective_status"] == "CAMPAIGN_PAUSED"
    assert managed.effective_status == "CAMPAIGN_PAUSED"

    # If post-write read fails, return effective_status=None and clear status_synced_at
    provider.get_meta_object.side_effect = [
        {
            "id": "1234567890",
            "account_id": "1984304298817094",
            "status": "ACTIVE",
            "effective_status": "CAMPAIGN_PAUSED",
            "adset_id": "999",
            "creative": {"id": "888"},
            "metadata": {"type": "ad"},
        },
        ProviderError("transient read error", retryable=True),
    ]
    r_unknown_eff = client.post(
        "/api/v1/delivery/meta/ads/1234567890/status",
        json={"account_id": "act_1984304298817094", "status": "PAUSED", "request_key": "pause-read-fail", "reason": "pause"},
    )
    assert r_unknown_eff.status_code == 200
    assert r_unknown_eff.json()["effective_status"] is None
    assert managed.effective_status is None
    assert managed.status_synced_at is None

    # Uncertain write timeout leaves durable uncertain row; retry returns 409 MUTATION_OUTCOME_UNKNOWN with 0 extra writes
    provider.get_meta_object.side_effect = None
    provider.get_meta_object.return_value = {
        "id": "1234567890",
        "account_id": "1984304298817094",
        "status": "PAUSED",
        "effective_status": "PAUSED",
        "adset_id": "999",
        "creative": {"id": "888"},
        "metadata": {"type": "ad"},
    }
    provider.update_meta_object.side_effect = ProviderError("Facebook connection failed", retryable=True, uncertain=True)
    calls_before = provider.update_meta_object.call_count
    r_timeout = client.post(
        "/api/v1/delivery/meta/ads/1234567890/status",
        json={"account_id": "act_1984304298817094", "status": "ACTIVE", "request_key": "ambig-key", "reason": "timeout test"},
    )
    assert r_timeout.status_code == 502
    assert r_timeout.json()["error"]["code"] == "FACEBOOK_WRITE_UNKNOWN"
    assert provider.update_meta_object.call_count == calls_before + 1

    r_retry = client.post(
        "/api/v1/delivery/meta/ads/1234567890/status",
        json={"account_id": "act_1984304298817094", "status": "ACTIVE", "request_key": "ambig-key", "reason": "timeout test"},
    )
    assert r_retry.status_code == 409
    assert r_retry.json()["error"]["code"] == "MUTATION_OUTCOME_UNKNOWN"
    assert provider.update_meta_object.call_count == calls_before + 1


def test_budget_comparability_strict_types_and_tiktok_decimal_precision(monkeypatch):
    from decimal import Decimal
    from app.services.tiktok_ads_service import minor_exponent_for_currency, serialize_tiktok_json

    db = FakeDB()
    user = _make_user()
    provider = Mock()
    provider.ad_account_id = "act_1984304298817094"
    provider.account_budget_info.return_value = {"id": "act_1984304298817094", "min_daily_budget": 1000}
    provider.update_meta_object.return_value = {"success": True}
    monkeypatch.setattr(delivery_api.DeliveryProvider, "for_user", classmethod(lambda cls, d, u: provider))
    client = _delivery_client(db, user)

    # Strict int/bool validation rejects coerced strings and booleans
    r_str = client.patch(
        "/api/v1/delivery/meta/adsets/555555/budget",
        json={"account_id": "act_1984304298817094", "daily_budget_minor": "5000", "request_key": "s1", "reason": "str"},
    )
    assert r_str.status_code == 422
    r_bool = client.patch(
        "/api/v1/delivery/meta/adsets/555555/budget",
        json={"account_id": "act_1984304298817094", "daily_budget_minor": True, "request_key": "s2", "reason": "bool"},
    )
    assert r_bool.status_code == 422

    # Lifetime-only Meta adset -> 422 BUDGET_MODE_UNSUPPORTED
    provider.get_meta_object.return_value = {
        "id": "555555",
        "account_id": "1984304298817094",
        "lifetime_budget": "50000",
        "optimization_goal": "OFFSITE_CONVERSIONS",
        "metadata": {"type": "adset"},
    }
    r_life = client.patch(
        "/api/v1/delivery/meta/adsets/555555/budget",
        json={"account_id": "act_1984304298817094", "daily_budget_minor": 6000, "request_key": "l1", "reason": "life"},
    )
    assert r_life.status_code == 422
    assert r_life.json()["error"]["code"] == "BUDGET_MODE_UNSUPPORTED"

    # Malformed min_daily_budget -> 502 FACEBOOK_READ_FAILED (fail closed)
    provider.get_meta_object.return_value = {
        "id": "555555",
        "account_id": "1984304298817094",
        "daily_budget": "10000",
        "optimization_goal": "OFFSITE_CONVERSIONS",
        "metadata": {"type": "adset"},
    }
    provider.account_budget_info.return_value = {"id": "act_1984304298817094", "min_daily_budget": "not-a-number"}
    r_mal = client.patch(
        "/api/v1/delivery/meta/adsets/555555/budget",
        json={"account_id": "act_1984304298817094", "daily_budget_minor": 12000, "request_key": "m1", "reason": "mal"},
    )
    assert r_mal.status_code == 502
    assert r_mal.json()["error"]["code"] == "FACEBOOK_READ_FAILED"

    # Exact 50% boundary allowed (10000 -> 15000), 50%+1 rejected (10000 -> 15001)
    provider.account_budget_info.return_value = {"id": "act_1984304298817094", "min_daily_budget": 1000}
    r_over = client.patch(
        "/api/v1/delivery/meta/adsets/555555/budget",
        json={"account_id": "act_1984304298817094", "daily_budget_minor": 15001, "request_key": "b-over", "reason": "over"},
    )
    assert r_over.status_code == 422
    assert r_over.json()["error"]["code"] == "BUDGET_DELTA_EXCEEDS_GUARDRAIL"
    r_exact = client.patch(
        "/api/v1/delivery/meta/adsets/555555/budget",
        json={"account_id": "act_1984304298817094", "daily_budget_minor": 15000, "request_key": "b-exact", "reason": "exact"},
    )
    assert r_exact.status_code == 200
    assert provider.update_meta_object.call_count == 1

    # Exact Decimal serialization for TikTok avoids IEEE-754 float precision loss
    encoded = serialize_tiktok_json({"budget": Decimal("90071992547409.93")})
    assert encoded == '{"budget":90071992547409.93}'
    assert minor_exponent_for_currency("JPY") == 0
    assert minor_exponent_for_currency("KWD") == 3
    assert minor_exponent_for_currency("USD") == 2


def test_google_shared_non_daily_and_tiktok_non_daily_budget_rejections(monkeypatch):
    db = FakeDB()
    user = _make_user()
    db.google_connections.append(
        SimpleNamespace(user_id=user.id, customer_id="1234567890", encrypted_refresh_token="enc", is_active=True)
    )
    db.google_connections.append(
        SimpleNamespace(user_id=user.id, customer_id="9999999999", encrypted_refresh_token="enc", is_active=False)
    )
    db.tiktok_connections.append(
        SimpleNamespace(user_id=user.id, advertiser_id="777888999", encrypted_refresh_token="enc", encrypted_access_token="enc", is_active=True)
    )
    monkeypatch.setattr(google_ads_api, "decrypt_token", lambda x: "plain-refresh")
    monkeypatch.setattr(google_ads_api, "get_valid_access_token", AsyncMock(return_value="tok"))
    g_update = AsyncMock()
    monkeypatch.setattr(google_ads_api, "update_google_campaign_budget", g_update)
    monkeypatch.setattr(type(google_ads_api.settings), "google_ads_enabled", property(lambda self: True))
    monkeypatch.setattr(tiktok_ads_api, "get_valid_access_token", AsyncMock(return_value="tt-tok"))
    tt_update = AsyncMock()
    monkeypatch.setattr(tiktok_ads_api, "update_tiktok_campaign_budget", tt_update)
    monkeypatch.setattr(type(tiktok_ads_api.settings), "tiktok_ads_enabled", property(lambda self: True))

    app = FastAPI()
    app.include_router(google_ads_api.router, prefix="/api/v1/google-ads")
    app.include_router(tiktok_ads_api.router, prefix="/api/v1/tiktok-ads")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_active_user] = lambda: user
    for route in app.routes:
        dependant = getattr(route, "dependant", None)
        if dependant:
            for dep in dependant.dependencies:
                if dep.call.__name__ == "permission_checker":
                    app.dependency_overrides[dep.call] = lambda: user
    client = TestClient(app)

    # Inactive Google connection -> 404
    r_inactive = client.patch(
        "/api/v1/google-ads/campaigns/42/budget",
        json={"customer_id": "9999999999", "daily_budget_micros": 50_000_000, "request_key": "g-inact", "reason": "test"},
    )
    assert r_inactive.status_code == 404

    # Shared Google budget -> 422 BUDGET_SHARED_UNSUPPORTED
    monkeypatch.setattr(
        google_ads_api,
        "get_google_campaign_budget",
        AsyncMock(return_value={"campaign_id": "42", "budget_resource_name": "customers/1234567890/campaignBudgets/9", "daily_budget_micros": 50_000_000, "explicitly_shared": True, "period": "DAILY", "total_amount_micros": 0}),
    )
    r_shared = client.patch(
        "/api/v1/google-ads/campaigns/42/budget",
        json={"customer_id": "1234567890", "daily_budget_micros": 60_000_000, "request_key": "g-shared", "reason": "test"},
    )
    assert r_shared.status_code == 422
    assert r_shared.json()["error"]["code"] == "BUDGET_SHARED_UNSUPPORTED"

    # Non-DAILY Google budget -> 422 BUDGET_MODE_UNSUPPORTED
    monkeypatch.setattr(
        google_ads_api,
        "get_google_campaign_budget",
        AsyncMock(return_value={"campaign_id": "42", "budget_resource_name": "customers/1234567890/campaignBudgets/9", "daily_budget_micros": 0, "explicitly_shared": False, "period": "CUSTOM_PERIOD", "total_amount_micros": 500_000_000}),
    )
    r_period = client.patch(
        "/api/v1/google-ads/campaigns/42/budget",
        json={"customer_id": "1234567890", "daily_budget_micros": 60_000_000, "request_key": "g-period", "reason": "test"},
    )
    assert r_period.status_code == 422
    assert r_period.json()["error"]["code"] == "BUDGET_MODE_UNSUPPORTED"

    # Non-daily TikTok budget (BUDGET_MODE_TOTAL / BUDGET_MODE_INFINITE) -> 422 BUDGET_MODE_UNSUPPORTED
    monkeypatch.setattr(
        tiktok_ads_api,
        "get_campaign_info",
        AsyncMock(return_value={"campaign_id": "99", "operation_status": "ENABLE", "budget_mode": "BUDGET_MODE_TOTAL", "daily_budget_minor": 50000}),
    )
    r_tt_total = client.patch(
        "/api/v1/tiktok-ads/campaigns/99/budget",
        json={"daily_budget_minor": 60000, "request_key": "tt-total", "reason": "test"},
    )
    assert r_tt_total.status_code == 422
    assert r_tt_total.json()["error"]["code"] == "BUDGET_MODE_UNSUPPORTED"
    assert g_update.call_count == 0
    assert tt_update.call_count == 0


def test_put_creative_requires_explicit_nullable_field_and_preflight_checks_new_contract():
    from scripts import workspace_preflight

    db = FakeDB()
    user = _make_user()
    managed = ManagedAd(
        id="mad-link-req",
        job_id=None,
        source_kind="external_adopted",
        owner_id=user.id,
        account_id="act_1984304298817094",
        fb_ad_id="12345",
        fb_adset_id="999",
        fb_creative_id="888",
        name="Adopted",
        creative_asset_id="550e8400-e29b-41d4-a716-446655440000",
        creative_snapshot={"asset_id": "550e8400-e29b-41d4-a716-446655440000"},
        binding_revision=1,
    )
    db.managed_ads.append(managed)
    client = _delivery_client(db, user)

    # Omitting creative_asset_id must fail with 422 instead of silently unlinking
    r_omit = client.put(
        f"/api/v1/delivery/managed-ads/{managed.id}/creative",
        json={"expected_revision": 1},
    )
    assert r_omit.status_code == 422
    assert managed.creative_asset_id == "550e8400-e29b-41d4-a716-446655440000"

    # Malformed non-UUID string fails with 422
    r_bad_uuid = client.put(
        f"/api/v1/delivery/managed-ads/{managed.id}/creative",
        json={"creative_asset_id": "not-a-uuid", "expected_revision": 1},
    )
    assert r_bad_uuid.status_code == 422

    # Explicit null unlinks cleanly
    r_unlink = client.put(
        f"/api/v1/delivery/managed-ads/{managed.id}/creative",
        json={"creative_asset_id": None, "expected_revision": 1},
    )
    assert r_unlink.status_code == 200
    assert r_unlink.json()["creative_asset_id"] is None
    assert r_unlink.json()["binding_revision"] == 2

    # Preflight requires delivery_mutations and all 11 new agent API operations
    assert "delivery_mutations" in workspace_preflight.REQUIRED_TABLES
    for path in (
        "/api/v1/delivery/meta/ads/{fb_ad_id}/status",
        "/api/v1/delivery/meta/adsets/{fb_adset_id}/budget",
        "/api/v1/delivery/managed-ads/adopt",
        "/api/v1/delivery/managed-ads/{managed_ad_id}/creative",
        "/api/v1/google-ads/campaigns/{campaign_id}/budget",
        "/api/v1/tiktok-ads/campaigns/{campaign_id}/pause",
        "/api/v1/tiktok-ads/campaigns/{campaign_id}/enable",
        "/api/v1/tiktok-ads/campaigns/{campaign_id}/budget",
    ):
        assert path in workspace_preflight.REQUIRED_API
