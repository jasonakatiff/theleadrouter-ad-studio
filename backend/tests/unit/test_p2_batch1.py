"""Regression tests for P2 Batch 1: Meta, Google Ads, TikTok, Lead Router, and Plugins."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import httpx
import pytest
from facebook_business.exceptions import FacebookRequestError

from app.core import plugin_config
from app.core.token_encryption import encrypt_token
from app.delivery import budget as delivery_budget
from app.delivery import cache as delivery_cache
from app.delivery import errors as delivery_errors
from app.delivery import provider as delivery_provider
from app.delivery import sync as delivery_sync
from app.delivery.models import DeliveryJob, DeliverySync, ManagedAd, ProviderCache
from app.models import (
    GoogleAdsConnection,
    MetaAdsConnection,
    PluginInstallation,
    PluginRun,
    TikTokAdsConnection,
)
from app.services import (
    account_sync,
    campaign_validation,
    facebook_service,
    google_ads_oauth,
    google_ads_service,
    leadrouter_service,
    meta_ads_oauth,
    meta_connection,
    plugin_service,
    tiktok_ads_service,
)


# --- P2-1: Unfinished Meta account choice never falls back to workspace token ---


def test_p2_1_unselected_personal_meta_does_not_fallback_to_managed_token(
    db_session, test_user, monkeypatch
):
    monkeypatch.setenv("FACEBOOK_ACCESS_TOKEN", "test-workspace-token")
    monkeypatch.setenv("FACEBOOK_AD_ACCOUNT_ID", "act_999")
    row = MetaAdsConnection(
        user_id=test_user.id,
        ad_account_id="act_111",
        account_name="Personal A",
        encrypted_access_token=encrypt_token("personal-tok"),
        is_active=False,
    )
    db_session.add(row)
    db_session.commit()
    try:
        public, token = meta_connection.resolve_meta_connection(db_session, test_user.id)
        assert public["state"] == "selection_required"
        assert public["connected"] is False
        assert token is None
    finally:
        db_session.delete(row)
        db_session.commit()


# --- P2-2: One inaccessible ad does not abort status sync for the whole account ---


def test_p2_2_import_status_marks_inaccessible_ad_and_continues(db_session, test_user):
    sync_row = DeliverySync(
        owner_id=test_user.id,
        account_id="act_123",
        kind="status",
        status="running",
        run_started_at=datetime.now(timezone.utc),
    )
    ad_missing = ManagedAd(
        owner_id=test_user.id,
        account_id="act_123",
        fb_ad_id="111",
        fb_adset_id="1001",
        fb_creative_id="2001",
        name="Missing Ad",
        effective_status="ACTIVE",
    )
    ad_ok = ManagedAd(
        owner_id=test_user.id,
        account_id="act_123",
        fb_ad_id="222",
        fb_adset_id="1001",
        fb_creative_id="2002",
        name="Healthy Ad",
        effective_status="PENDING_REVIEW",
    )
    db_session.add_all([sync_row, ad_missing, ad_ok])
    db_session.commit()

    provider = Mock()
    provider.ad_statuses.return_value = {
        "222": {"id": "222", "account_id": "123", "effective_status": "ACTIVE"},
    }
    settings_obj = SimpleNamespace(
        status_interval_seconds=60,
        stable_status_interval_seconds=3600,
        account_requests_per_minute=60,
        import_requests_per_minute=60,
        api_daily_request_limit=1000,
    )
    try:
        delivery_sync.import_status(
            db_session, provider, sync_row, [ad_missing, ad_ok], settings_obj
        )
        db_session.refresh(ad_missing)
        db_session.refresh(ad_ok)
        assert ad_missing.effective_status == "INACCESSIBLE"
        assert ad_ok.effective_status == "ACTIVE"
    finally:
        db_session.delete(ad_missing)
        db_session.delete(ad_ok)
        db_session.delete(sync_row)
        db_session.commit()


# --- P2-3: Admin can retry or abandon pre-ad needs_reconciliation jobs ---


def test_p2_3_admin_can_resolve_early_needs_reconciliation_job(
    client, db_session, test_user, auth_headers
):
    from app.models import Role

    admin_role = db_session.query(Role).filter(Role.name == "admin").first()
    if admin_role and admin_role not in test_user.roles:
        test_user.roles.append(admin_role)
    job = DeliveryJob(
        owner_id=test_user.id,
        request_key=f"req-{uuid4()}",
        request_hash="h" * 64,
        kind="launch",
        name="Early Stuck Job",
        account_id="act_123",
        stage="creative",
        status="needs_reconciliation",
        payload={"adset_id": "99"},
        results={"image_hash": "abc"},
        failure_id=str(uuid4()),
        error_code="META_WRITE_UNKNOWN",
        error_message="Uncertain creative create",
    )
    db_session.add(job)
    db_session.commit()
    try:
        resp_retry = client.post(
            f"/api/v1/delivery/jobs/{job.id}/resolve",
            json={"action": "retry"},
            headers=auth_headers,
        )
        assert resp_retry.status_code == 200
        assert resp_retry.json()["status"] == "queued"

        db_session.refresh(job)
        assert job.status == "queued"
        job.status = "needs_reconciliation"
        db_session.commit()
        resp_abandon = client.post(
            f"/api/v1/delivery/jobs/{job.id}/resolve",
            json={"action": "abandon"},
            headers=auth_headers,
        )
        assert resp_abandon.status_code == 200
        assert resp_abandon.json()["status"] == "cancelled"

        # Stage ad must still require /reconcile
        db_session.refresh(job)
        job.status = "needs_reconciliation"
        job.stage = "ad"
        db_session.commit()
        resp_ad = client.post(
            f"/api/v1/delivery/jobs/{job.id}/resolve",
            json={"action": "retry"},
            headers=auth_headers,
        )
        assert resp_ad.status_code == 409
    finally:
        db_session.delete(job)
        db_session.commit()


# --- P2-4: matches_job allows caller-supplied reused creative without launch marker ---


def test_p2_4_matches_job_skips_marker_for_reused_creative():
    reused_job = SimpleNamespace(
        id="job-1",
        name="My Ad",
        account_id="act_123",
        payload={"adset_id": "555", "creative_id": "777", "reused_creative": True},
        results={},
    )
    resumed_job = SimpleNamespace(
        id="job-1b",
        name="My Ad",
        account_id="act_123",
        payload={"adset_id": "555", "resume_creative_id": "777"},
        results={"creative_id": "777"},
    )
    remote = {
        "name": "My Ad",
        "account_id": "123",
        "adset_id": "555",
        "creative": {"id": "777", "name": "Existing Creative Without Marker"},
    }
    assert delivery_provider.matches_job(reused_job, remote) is True
    assert delivery_provider.matches_job(resumed_job, remote) is True
    assert delivery_provider.matches_job(reused_job, {**remote, "name": "Other Ad"}) is False

    created_job = SimpleNamespace(
        id="job-2",
        name="My Ad",
        account_id="act_123",
        payload={"adset_id": "555"},
        results={"creative_id": "777"},
    )
    assert delivery_provider.matches_job(created_job, remote) is False


# --- P2-5 & P2-6: Partial lists are not cached; provider load runs outside DB tx ---


def test_p2_5_and_p2_6_cached_metadata_skips_partial_and_runs_outside_tx(db_session):
    engine = db_session.get_bind()
    key = f"test_p2_cache_{uuid4()}"
    calls = []

    def partial_loader():
        calls.append("load")
        return delivery_cache.PartialResult([{"id": "1"}])

    res1 = delivery_cache.cached_metadata(key, "tok", engine, partial_loader)
    assert res1 == [{"id": "1"}]

    # Must NOT have cached the partial result
    res2 = delivery_cache.cached_metadata(key, "tok", engine, partial_loader)
    assert res2 == [{"id": "1"}]
    assert len(calls) == 2

    # Full result IS cached
    def full_loader():
        calls.append("full")
        return [{"id": "1"}, {"id": "2"}]

    full1 = delivery_cache.cached_metadata(key, "tok", engine, full_loader)
    full2 = delivery_cache.cached_metadata(key, "tok", engine, full_loader)
    assert full1 == full2 == [{"id": "1"}, {"id": "2"}]
    assert calls.count("full") == 1

    db_session.query(ProviderCache).filter(ProviderCache.key.like(f"{key}:%")).delete(
        synchronize_session=False
    )
    db_session.commit()


# --- P2-7: Meta rate-limit codes 80000, 80003, 80014 classified as transient ---


@pytest.mark.parametrize("code", [80000, 80003, 80014])
def test_p2_7_meta_rate_limit_codes_are_retryable(code):
    err = FacebookRequestError(
        message="Rate limit",
        request_context={},
        http_status=400,
        http_headers={},
        body={"error": {"code": code, "message": "Too many calls"}},
    )
    classified = delivery_errors.classify_write_error(err, "ad")
    assert classified.code == "META_RATE_LIMIT"
    assert classified.automatic is True
    assert classified.safe_to_retry is True

    fake_resp = Mock(status_code=400)
    fake_resp.json.return_value = {"error": {"code": code}}
    assert delivery_budget.response_status(fake_resp) == 429


# --- P2-8: Overview Meta conversions do not double-count overlapping purchase events ---


def test_p2_8_extract_conversions_avoids_double_counting_purchases():
    actions = [
        {"action_type": "purchase", "value": "5"},
        {"action_type": "offsite_conversion.fb_pixel_purchase", "value": "5"},
        {"action_type": "lead", "value": "2"},
        {"action_type": "offsite_conversion.fb_pixel_lead", "value": "2"},
    ]
    assert facebook_service.FacebookService._extract_conversions(actions) == 7.0
    assert facebook_service.FacebookService._extract_conversions(
        [{"action_type": "purchase", "value": "3"}]
    ) == 3.0


# --- P2-9: Invalid VIDEO_VIEWS goal removed from OUTCOME_ENGAGEMENT ---


def test_p2_9_video_views_goal_removed():
    goals, _ = campaign_validation.OBJECTIVES["OUTCOME_ENGAGEMENT"]
    assert "VIDEO_VIEWS" not in goals
    assert "THRUPLAY" in goals


# --- P2-11: Meta OAuth account discovery paginates across pages ---


@pytest.mark.anyio
async def test_p2_11_list_ad_accounts_follows_pagination(monkeypatch):
    pages = [
        {
            "data": [{"id": "act_1", "name": "One"}],
            "paging": {"next": "https://graph/next", "cursors": {"after": "cur_2"}},
        },
        {
            "data": [{"id": "act_2", "name": "Two"}],
            "paging": {},
        },
    ]
    seen_headers = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None, headers=None):
            seen_headers.append(headers)
            idx = 1 if params and params.get("after") == "cur_2" else 0
            return httpx.Response(200, json=pages[idx])

    monkeypatch.setattr(meta_ads_oauth.httpx, "AsyncClient", FakeAsyncClient)
    accounts = await meta_ads_oauth.list_ad_accounts("meta-tok-123")
    assert [a["id"] for a in accounts] == ["act_1", "act_2"]
    assert all(h.get("Authorization") == "Bearer meta-tok-123" for h in seen_headers)


# --- P2-12: Transient account_sync error classification ---


def test_p2_12_transient_sync_error_detection():
    err_500 = FacebookRequestError(
        message="Server error",
        request_context={},
        http_status=500,
        http_headers={},
        body={"error": {"code": 2, "is_transient": True}},
    )
    assert account_sync._is_transient_sync_error(err_500) is True
    assert account_sync._is_transient_sync_error(TimeoutError("timeout")) is True
    assert account_sync._is_transient_sync_error(ValueError("bad schema")) is False


# --- P2-13: Video creative preserves description as link_description ---


def test_p2_13_video_creative_maps_description():
    svc = facebook_service.FacebookService.__new__(facebook_service.FacebookService)
    fake_account = Mock()
    svc._get_account = Mock(return_value=fake_account)

    svc.create_creative(
        {
            "page_id": "123",
            "video_id": "999",
            "primary_text": "Body text",
            "headline": "Headline",
            "description": "Link subtitle",
            "website_url": "https://example.com",
        }
    )
    params = fake_account.create_ad_creative.call_args.kwargs["params"]
    assert params["object_story_spec"]["video_data"]["link_description"] == "Link subtitle"


# --- P2-15: Google transient outage does not deactivate connection ---


@pytest.mark.anyio
async def test_p2_15_google_transient_refresh_error_keeps_connection_active(
    db_session, test_user, monkeypatch
):
    conn = GoogleAdsConnection(
        user_id=test_user.id,
        customer_id="1234567890",
        encrypted_refresh_token=encrypt_token("g-refresh"),
        encrypted_access_token=encrypt_token("g-old"),
        access_token_expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
        is_active=True,
    )
    db_session.add(conn)
    db_session.commit()
    monkeypatch.setattr(google_ads_service, "_require_configured", lambda: None)

    async def transient_fail(*args, **kwargs):
        raise google_ads_oauth.GoogleOAuthError("Temporary outage", error_code="temporarily_unavailable")

    monkeypatch.setattr(google_ads_service, "refresh_access_token", transient_fail)
    try:
        with pytest.raises(google_ads_service.GoogleAdsConnectionError):
            await google_ads_service.get_valid_access_token(db_session, conn)
        db_session.refresh(conn)
        assert conn.is_active is True

        async def revoked_fail(*args, **kwargs):
            raise google_ads_oauth.GoogleOAuthError("Revoked", error_code="invalid_grant")

        monkeypatch.setattr(google_ads_service, "refresh_access_token", revoked_fail)
        with pytest.raises(google_ads_service.GoogleAdsConnectionError):
            await google_ads_service.get_valid_access_token(db_session, conn)
        db_session.refresh(conn)
        assert conn.is_active is False
    finally:
        db_session.delete(conn)
        db_session.commit()


# --- P2-19: TikTok refresh updates sibling advertiser rows from same grant ---


@pytest.mark.anyio
async def test_p2_19_tiktok_refresh_updates_sibling_advertisers(
    db_session, test_user, monkeypatch
):
    shared_refresh = encrypt_token("shared-rt-1")
    expired = datetime.now(timezone.utc) - timedelta(hours=1)
    c1 = TikTokAdsConnection(
        user_id=test_user.id,
        advertiser_id="adv-1",
        encrypted_refresh_token=shared_refresh,
        encrypted_access_token=encrypt_token("old-at"),
        access_token_expires_at=expired,
        is_active=True,
    )
    c2 = TikTokAdsConnection(
        user_id=test_user.id,
        advertiser_id="adv-2",
        encrypted_refresh_token=shared_refresh,
        encrypted_access_token=encrypt_token("old-at"),
        access_token_expires_at=expired,
        is_active=False,
    )
    db_session.add_all([c1, c2])
    db_session.commit()

    monkeypatch.setattr(tiktok_ads_service, "_require_configured", lambda: None)

    async def fake_refresh(_rt):
        return {
            "access_token": "new-at-999",
            "refresh_token": "new-rt-999",
            "expires_in": 7200,
        }

    monkeypatch.setattr(tiktok_ads_service, "refresh_access_token", fake_refresh)
    try:
        tok = await tiktok_ads_service.get_valid_access_token(db_session, c1)
        assert tok == "new-at-999"
        db_session.refresh(c2)
        assert c2.encrypted_access_token == c1.encrypted_access_token
        assert c2.encrypted_refresh_token == c1.encrypted_refresh_token
    finally:
        db_session.delete(c1)
        db_session.delete(c2)
        db_session.commit()


# --- P2-34: LeadRouter skips malformed campaign record instead of failing whole list ---


def test_p2_34_leadrouter_skips_malformed_campaign_item(monkeypatch):
    valid_id = str(uuid4())
    payload = {
        "data": [
            {"id": valid_id, "name": "Good Campaign", "status": "active"},
            {"id": "not-a-uuid", "name": "Bad Record", "status": "active"},
        ],
        "pagination": {"total": 2, "limit": 100, "offset": 0, "hasMore": False},
    }
    monkeypatch.setattr(
        leadrouter_service,
        "make_client",
        lambda: httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
        ),
    )
    result = leadrouter_service.campaigns("lr-key", "partner")
    assert len(result.data) == 1
    assert str(result.data[0].id) == valid_id


# --- P2-35: Old finished plugin runs are pruned instead of bricking at MAX_RUNS ---


def test_p2_35_plugin_prune_finished_runs_prevents_permanent_lockout(
    db_session, test_user, monkeypatch
):
    inst = PluginInstallation(
        user_id=test_user.id,
        slug=f"prune-test-{uuid4().hex[:8]}",
        version="1.0.0",
        document={"name": "Prune Test"},
        package_digest="a" * 64,
        enabled=True,
        configuration={},
    )
    db_session.add(inst)
    db_session.flush()
    old_ts = datetime.now(timezone.utc) - timedelta(days=45)
    runs = [
        PluginRun(
            installation_id=inst.id,
            request_id=str(uuid4()),
            input_digest="b" * 64,
            package_digest="a" * 64,
            inputs={},
            configuration={},
            status="succeeded",
            created_at=old_ts,
            completed_at=old_ts,
            expires_at=old_ts + timedelta(hours=1),
        )
        for _ in range(3)
    ]
    db_session.add_all(runs)
    db_session.commit()
    try:
        monkeypatch.setattr(plugin_config, "MAX_RUNS", 3)
        plugin_service.prune_finished_runs(db_session, test_user.id)
        db_session.commit()
        remaining = (
            db_session.query(PluginRun)
            .filter(PluginRun.installation_id == inst.id)
            .count()
        )
        assert remaining == 0
    finally:
        db_session.query(PluginRun).filter(PluginRun.installation_id == inst.id).delete()
        db_session.delete(inst)
        db_session.commit()
